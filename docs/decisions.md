# Decision Log

## 11-20-2026 (ISA v0 freeze)

- **Private 32x16 program memory per engine.** Engines never contend for fetch,
  and a second engine costs only its own memory. Alternative: one shared memory
  with a wider PC. Rejected because small duplicated blocks suit the 8x4 tile
  and every target program fits (I2C master is 31 words).
- **Page-relative JMP with a 5-bit target.** Covers all 32 words in v0, and a
  larger memory in v1 needs no new encoding.
- **Latch-time FIFO acceptance in the host port.** The status byte returned
  during a PUSH or POP frame is latched one clock after the 8th bit, and the
  same latched flags decide whether that command is applied. The host knows from
  the reply whether its byte went in or came out, no second round trip.
- **No autopull, side-set or fractional divider in v0.** Each is deferred until
  a protocol needs it; see "Deferred to v1" in docs/isa-v0.md.

## 11-21-2026 (clarifications; spec, model and top updated)

- Pin writes register at the clock edge that completes the instruction; the
  write strobes are combinational during the tick cycle.
- The divider counter is held at zero while RUN = 0, so the first tick comes
  exactly CLKDIV clocks after RUN rises. Everything else holds.
- MOV with dst 5..7, src 5..7 or op 3 is a NOP: pc + 1, delay applied. dst 4
  (NULL) is a defined discard. Opcodes 9..15 are NOPs too.
- SPI host timing: CS stays low at least 4 core clocks after the 24th SCK rise;
  MOSI is stable one clock either side of each SCK rise.
- PROG is ignored, and PTR unchanged, while that engine's RUN = 1. CFG is
  accepted at any time.
- STALLED is the result of the last execution attempt. It holds while RUN = 0
  and clears on CLR or reset.

## 11-22-2026 (checkpoint)

- **Checkpoint met four days early; staying with the custom engine.** Two UART
  bytes pushed through the SPI host port leave TX with the reference model's
  exact bit timing and decode correctly (uart_tx_bytes_match_model). The RISC-V
  fallback should not be needed.

## 11-22-2026 (first hardening run)

- **50 MHz confirmed.** The first 8x4 hardening run (one engine) has no setup or
  hold violations in the fast, typical and slow corners, passes DRC and LVS, and
  the gate-level test passes. The 25 MHz fallback is not needed. The design uses
  about 7% of the core area, so more engines fit.

## 11-23-2026 (roadmap after version 0)

- **Flexibility probe before any version 1 design.** The chip has been tested
  against the competition page's own protocol list, in the Python model only,
  and the result has also been recorded by Claude in docs/flexibility-probe.md.
  Each row is judged against the whole chip (4-byte FIFOs, one byte per
  196-clock host frame), not only the instruction set, and probe tests pace the
  host at that rate. Nothing under src/ changes during the probe. The gap list
  is going to drive my version 1 decisions.
- **WS2812 program written by me** from a brief, I'm going to write this one
  end-to-end to learn the instruction set as a programmer.
- **Order after the probe:** version 1 decisions, version 1 build with me
  updating the engine with the changes from the contract and failing tests,
  deeper verification, potential FPGA prototype, and a final write-up.

## 11-25-2026 (timing margin rule)

- **Protocol programs must keep at least 50 ns inside every datasheet window**
  when the host keeps up. The first WS2812 version met every window with zero
  margin and passed the decoder, so the decoder alone is not enough. Starvation
  limits are tested separately and are allowed to sit on a limit.

## 11-29-2026 (version 1 decisions)

- **Four engines.** NENGINES goes from 1 to 4. Each engine keeps its own 32-word
  memory, FIFOs and config. Four is what it takes to run UART transmit, UART
  receive, SPI and I2C at the same time, it is the most the host frame's 2-bit
  engine field can address, and the RTL change was one parameter. Before the
  run, Claude's synthesis against the IHP cell library estimated about 26% of
  the core for four engines. The hardened figures are in the next entry.
- **A time-sliced datapath rejected.** One copy of the execute logic could serve
  the four engines in turn. The logic that could be shared is 866 cells, about
  14% of one engine; the rest is program memory, FIFOs and config that every
  engine needs anyway, so sharing saves under 3 points of core area. It would
  make the fastest tick 80 ns instead of 20 ns. In the model the best worst-case
  WS2812 margin then drops from 80 ns to 20 ns, under the 50 ns rule, and 921600
  baud misses tolerance (+4.3% or -3.1%).
- **No instruction-set change, and DEPTH stays 32.** The probe's rows are now
  marked in docs/flexibility-probe.md: four to prove with programs on the chip
  as it is (UART at 460800 and 921600, I2C read with repeated START, SPI target,
  1-Wire) and seven left as recorded. No row needs a chip change. The I2C read
  was the row expected to need a larger memory. A host-driven version, where the
  host sends START, STOP and shift commands, assembled to 31 words and ran in
  the model in a scratch test by Claude. I will write that program myself from a
  brief. CAN as a bus node, low-speed USB and 10 Mbit Ethernet each need several
  chip changes at once and stay out.
- **A bridge between engines, to be built.** A new config register links an
  engine's TX FIFO to another engine's RX FIFO, so bytes cross between engines
  without the host. Three rules. If two engines link to the same source, the
  higher-numbered engine gets every byte and nothing is copied to both, the same
  way the higher-numbered engine wins a pin. The host is refused on a linked
  FIFO: a linked TX FIFO reads full and a linked RX FIFO reads empty. Frame
  boundaries are the programs' job (a count byte or command bytes), with no
  extra hardware. Claude's scratch prototype was 26 lines in src/project.v, with
  the engine, host port, FIFO and instruction set untouched, and about a quarter
  of one percent of the core.
- **RX_OVF gets its own clear, to be built with the bridge.** Today the flag
  clears only with a full engine clear, which restarts the program and empties
  both FIFOs (gap H in the probe). The mechanism goes in the version 1 spec.
- **Order of work:** merge four engines, then the bridge and the RX_OVF fix,
  then the four proves starting with the I2C read, then the bridge demos (UART
  to SPI, UART to I2C and back with no host, SPI controller to SPI target on one
  chip), then the version 1 spec, deeper verification and the write-up.

## 11-29-2026 (four-engine hardening run)

- **Four engines confirmed at 50 MHz.** The 8x4 hardening run with NENGINES = 4
  (gds run 23) has no setup or hold violations in the fast, typical and slow
  corners. Worst setup slack is 7.12 ns in the slow corner, 11.81 ns typical and
  14.04 ns fast, against a 20 ns clock. Worst hold slack is 0.10 ns in the fast
  corner, 0.29 ns typical and 0.62 ns slow. DRC and LVS are clean, there are no
  antenna, max-slew or max-cap violations, precheck passes all ten checks, and
  the nine chip tests pass on the gate-level netlist.
- **Area.** Standard cells fill 31.2% of the core in the final layout: 21,387
  cells, 2,854 of them flip-flops. The Tiny Tapeout run summary reports 27.64%.
  The flow added about 3,000 delay cells after the clock tree to fix hold times,
  which is about 4 points of that area.
- **Run time.** A full run now takes about two and a half hours: 1 h 39 m for
  the layout and 51 m for precheck, 45 m of that in one DRC step.

## 11-30-2026 (bridge and RX_OVF clear, built)

- **LINK register.** Config register 6, one per engine, 3 bits: bit 2 enables
  the link and bits 1:0 name the source engine. It is written to the destination
  engine and feeds that engine's TX FIFO from the source engine's RX FIFO. It
  resets to 0, can be written at any time, and is not changed by an engine CLR.
  An engine may link to itself.
- **One byte per clock.** On every clock each enabled link moves one byte if the
  source RX FIFO is not empty and the destination TX FIFO is not full, judged on
  the flags at the start of the clock. RUN plays no part.
- **Shared source.** When several enabled links name the same source, only the
  highest-numbered destination is served, also while its own TX FIFO is full. A
  byte is never copied to two engines.
- **The host is refused through the status byte.** An engine whose LINK is
  enabled reads TX_FULL = 1. An engine whose RX FIFO is named by an enabled LINK
  reads RX_VALID = 0 and an RX head of 0. TX_EMPTY, RX_FULL and RX_OVF keep
  showing the real FIFO state. The host port already accepts a PUSH or POP from
  those two bits, so src/host_port.v did not change, and the latched status is
  still an exact acknowledgement.
- **CLR needs no link logic.** The FIFO's flush wins over a push or pop in the
  same clock. A byte that crosses a link in the clock of the destination's CLR
  is flushed with that TX FIFO.
- **RX_OVF clear is CTRL bit 2.** Writing 1 clears that engine's RX_OVF and
  nothing else. RUN still comes from bit 0 of the same write. If the engine
  drops a byte in the same clock as the clear, the flag stays set. Claude
  proposed bit 2 and I confirmed it: CTRL already holds CLR beside RUN, the
  clear needs no new flop, and config register 7 stays free.
- **Where it is written down.** docs/isa-v0.md stays frozen. The version 1 text
  for LINK, CTRL bit 2 and the status rules is in docs/isa-v1.md.
- **Cost.** About 45 lines in src/project.v. The engine, the host port and the
  FIFO are unchanged. Area and timing come from the hardening run.

## 12-01-2026 (bridge hardening run)

- **The bridge holds 50 MHz.** The 8x4 hardening run for the bridge and the
  RX_OVF clear (commit f14371c) has no setup or hold violations in the fast,
  typical, and slow corners. Worst setup slack is 7.11 ns in the slow corner,
  11.81 ns typical and 14.06 ns fast, against a 20 ns clock; the four-engine run
  had 7.12, 11.81, and 14.04 ns. Worst hold slack is 0.12 ns in the fast corner,
  0.32 ns typical and 0.66 ns slow. DRC and LVS are clean, there are no antenna,
  max-slew or max-cap violations, precheck passes all ten checks, and the 19
  chip tests pass on the gate-level netlist.
- **Area.** The bridge costs about a third of one percent of the core, close to
  the quarter of one percent the prototype predicted. Standard cells fill 31.5%
  of the core in the final layout, up from 31.2%: 21,804 cells, 417 more than
  before, and 2,866 flip-flops, 12 more, which are the four 3-bit LINK
  registers. The Tiny Tapeout run summary reports 27.91%, up from 27.64%. Routed
  wire length grew by 8%.
- **Run time.** 2 h 23 m in all: 1 h 33 m for the layout, 50 m for precheck and
  7 m for the gate-level test.

## 12-02-2026 (I2C read proved; I2C timing rules)

- **The I2C read is a host-driven pump, and DEPTH stays 32.**
  programs/i2c_pump.s takes three commands from the host: 9 is START, 0 is STOP,
  and 1 to 8 shifts that many bits and returns what was on SDA. The host builds
  every transaction from them, four pushes and two pops per byte on the bus. It
  is 31 words with no chip change, which settles the row that the 11-29 entry
  expected to need a larger memory. The command set is the one Claude's scratch
  version used. I wrote the program myself from Claude's brief.
- **The 50 ns margin rule of 11-25 applies to I2C.** Every I2C time, the SCL
  period included, stays at least 50 ns inside its specification limit. Until
  now the I2C timing tests accepted a time exactly on its limit, so nothing
  caught it when my pump, and the dividers Claude picked for the write program
  on 12-01, left times with 0 to 20 ns to spare. The timing tests of both
  programs now ask for the 50 ns.
- **I2C timing must also hold with a slow SCL rise.** Every rise time up to the
  specification's maximum counts: 1000 ns at 100 kHz and 300 ns at 400 kHz. A
  program counts from the tick in which it saw SCL high, not from the rise, so a
  time that starts at an SCL rise is only guaranteed to be one tick shorter than
  its count, plus three clocks. My first pump version had STOP setup exactly on
  4.0 us with ideal edges and 3.26 us with a 740 ns rise. Both I2C programs are
  now tested at every allowed rise time, one clock apart. Only the rise of SCL
  is modelled; SDA and the falling edges stay ideal.
- **Pump timing.** The SCL cycle is 14 ticks, 7 low and 7 high. CLKDIV 36 and 10
  give 99.2 and 357.1 kHz at 50 MHz, and CLKDIV 44 and 12 give 97.4 and 357.1
  kHz at 60 MHz. The smallest margin is 80 ns, on the SCL period at 50 MHz and
  100 kHz. Claude named the instructions that set the short times. I chose the
  delays and worked out the dividers.
- **The write program follows the same rules.** programs/i2c_master.s has one
  more tick on its ACK wait and on its STOP wait, so every SCL cycle is 12
  ticks. Before that it failed at 100 kHz with an SCL rise between 600 and 860
  ns. Its dividers are now 42 and 12 at 50 MHz (99.2 and 347.2 kHz) and 51 and
  14 at 60 MHz (98.0 and 357.1 kHz), the smallest that keep 50 ns everywhere.
  Claude made this change after I approved it.

## 12-03-2026 (60 MHz trial run)

- **One trial run, no commitment to switch.** I adopt 60 MHz only if the finer
  timing buys something, because every program's timing constants would need
  redoing.
- **The hardening period is CLOCK_PERIOD in src/config.json, not clock_hz in
  info.yaml.** clock_hz goes into the datasheet and is the clock the demo board
  supplies. The trial is the branch trial/60mhz (commit e36e2e1) with
  CLOCK_PERIOD at 16.66 ns instead of 20.
- **The trial closed timing with the same layout.** No setup or hold violations
  in the three corners. Worst setup slack is 4.26 ns in the slow corner, 8.74 ns
  typical and 10.80 ns fast, against 7.60, 12.08 and 13.48 ns in main's run of
  the same day at 20 ns. The longest path is 12.40 ns in both. Hold slack, cell
  count and utilization are identical. DRC and LVS are clean, there are no
  antenna violations, precheck passes and the 20 chip tests pass on the
  gate-level netlist. Adopting 60 MHz would change what the timing check covers,
  not the layout. Not decided, and the branch is not merged.
- **The flow changed under main.** Between main's runs of 12-02 and 12-03, with
  no change under src/, Tiny Tapeout's flow went from LibreLane 3.1.0.dev4 to
  3.1.0.dev8 and to a newer IHP PDK. The same sources now give 22,689 cells
  instead of 21,804, 31.6% of the core instead of 31.5%, and a worst slack of
  7.60 ns for setup and 0.08 ns for hold instead of 7.11 and 0.12. The figures
  in the 12-01 entry are from the older flow. The flow is not pinned, so the
  final figures come from the last run.
- **The demo board does not force the choice.** Its RP2350 makes 50 MHz the same
  way as 60 MHz: an integer PLL from the 12 MHz crystal to 100 or 120 MHz,
  divided by two. Tiny Tapeout has measured only 60 MHz. This is from reading
  the firmware and the board files. No board was run.
- **The design fits the iCE40UP5K, by a local estimate.** The FPGA workflow
  failed in its toolchain download before it reached the design. The same
  synthesis run locally gives 3,324 LUTs, 818 flip-flops and 4 block RAMs, 63 to
  78% of the 5,280 logic cells. Place and route was not run.

## 12-03-2026 (SPI target contract)

- **What the program does.** programs/spi_target.s is an SPI target, mode 0,
  most significant bit first, with CS, SCK and MOSI on inputs 2, 3 and 4 and
  MISO on output 5, so that the outputs of programs/spi_master.s wire straight
  across for the bridge demo. Each slot sends the oldest byte in the TX FIFO, or
  a filler byte of my choice when nothing is queued. Every byte clocked in is
  pushed as soon as its eighth bit is in, and is dropped with RX_OVF set when
  the RX FIFO is full.
- **Timing.** MISO changes only while SCK is low, and every bit is on MISO at
  least 50 ns before the rising edge that reads it, by the rule of 11-25. I
  state the shortest SCK half period at which that holds. It has to be 25 clocks
  or fewer, which is 1 MHz at 50 MHz.
- **CS is used once.** After a start the program waits for CS high and then low,
  and from there it counts bytes. Two limits are accepted: a frame cut off in
  the middle of a byte leaves the program out of step until the host sends CLR
  and RUN, and MISO is always driven, so the bus cannot be shared. Ignoring CS
  entirely would leave a program started in mid-traffic out of step. Recovering
  from a cut-off frame would need a frame length from the host. Claude proposed
  the contract and I approved it.

## 12-04-2026 (SPI target proved; margin rule on MOSI)

- **The SPI target fits: 14 words, no chip change, SCK down to a half period of
  7 clocks.** That is 3.571 MHz at 50 MHz and 4.286 MHz at 60 MHz. The chip
  answers an edge in four clocks and the 50 ns rule takes three more. MISO has
  60 ns at 50 MHz and exactly 50 ns at 60 MHz. Sustained traffic stays limited
  by the host port to 1 MHz, and faster traffic to the 4 bytes the FIFOs hold. I
  wrote the program myself from Claude's brief. Row 6 of
  docs/flexibility-probe.md has the details.
- **The first version ran at 8 clocks.** It had a jump between the WAIT for the
  falling edge and the OUT, one more clock on the stretch that sets the speed.
  Claude's review pointed at it. I put a second OUT directly after the WAIT.
- **The filler byte is 0x00.** PULL NOBLOCK on an empty TX FIFO copies X, and a
  CLR leaves X at zero, so the program needs no instruction for it.
- **The 50 ns margin rule applies to the MOSI read as well.** Every bit is read
  from MOSI at least 50 ns before the falling edge that moves it on. Until today
  the contract had a margin on MISO only, and a program that read MOSI on its
  last valid clock passed every test. Claude pointed out the gap and I asked for
  the check. My program reads MOSI 100 ns before the edge at 50 MHz and 83 ns at
  60 MHz.
- **How to count a program that follows an edge.** From an input edge to an
  output: the ticks from the WAIT that sees the edge through the OUT, both
  included, times CLKDIV, plus the synchronizer's two clocks. From an input edge
  to reading another input: the ticks times CLKDIV and nothing more, because
  both pass the synchronizer. Claude's brief first added the two clocks
  everywhere, which was two clocks too strict. An independent review caught it.
- **Timing tests try every alignment of the bus against the tick.** With CLKDIV
  above 1 an edge can come on any clock of a tick, and a single alignment can
  pass by luck. The MISO and MOSI tests shift the bus by 0 to CLKDIV - 1 clocks
  and the worst case counts. This also came from the review.

## 12-04-2026 (SPI target checked with a third-party controller)

- **A second opinion from code this project did not write.** The brief, the
  model tests and the chip test for programs/spi_target.s were all built around
  the project's own simulated controller in mockingbird/spi.py, so they share
  one understanding of SPI. test/test_spi_cocotbext.py runs the program on the
  chip with SpiMaster from cocotbext-spi 0.6.2 on the pins instead, set up from
  the brief: mode 0, most significant bit first, CS active low. The expected
  bytes are a table in the test, and nothing is computed with mockingbird/spi.py
  or the model. I asked for the check and set those rules. Claude wrote the
  test.
- **It agrees with the existing tests on every byte.** The bytes are right in
  both directions at a half period of 7 clocks and at 25, in one frame of four
  bytes and in two frames of two with CS high for one SCK period between them,
  with a pause between bytes and with none. Versions of the program that use the
  wrong edges, or put the first MISO bit out late, fail.
- **It does not check the 50 ns margins.** SpiMaster reads MISO at the rising
  edge itself and moves MOSI at the falling edge itself. A claimed half period
  of 5 or 6 clocks passes it, and tests/test_spi_target.py rejects both. The
  half period of 7 clocks and the two margin rules are still shown only by the
  project's own controller and the model.
- **It does not tell a mode 0 controller from a mode 1 controller.** With
  SpiMaster set to mode 1 the bytes are still right, because bench edges are
  ideal: MOSI moves exactly at the rising edge and the chip reads it just after,
  and the chip keeps each MISO bit until four clocks after the falling edge. A
  program written for mode 1 fails, so the program's own edges are checked.
- **Not all of the path is third-party.** A small adapter maps the controller's
  single-bit signals onto the testbench vectors, and the host port driver comes
  from test/test.py. Neither decides when a bus edge happens or what a byte
  should be.

## 12-05-2026 (UART checked with cocotbext-uart; three buses decoded by sigrok)

- **No wait without an upper bound in a chip test. Not yet true of
  test/test.py.** CI's gate-level job has no time limit of its own, so that is
  the rule. An independent review found a loop in test/test_spi_cocotbext.py
  that popped the RX FIFO until it was empty. It now stops one byte past what
  was sent, and a program that never stops pushing fails the test in seconds.
  The two new test modules follow the rule. A second review found four more
  pop-until-empty loops in test/test.py, and tests without a timeout there and
  in test/test_spi_cocotbext.py. Open.
- **A second opinion on the UART programs from cocotbext-uart 0.1.4.**
  test/test_uart_cocotbext.py runs programs/uart_tx.s and programs/uart_rx.s on
  the chip with UartSink and UartSource on the lines: each way alone at 115200
  baud, both ways at once at 115200, 230400 and 9600, an overflow of the RX
  FIFO, and a frame with a bad stop bit. The expected bytes are tables in the
  test. The library runs at the nominal rate, 434 clocks per bit at 115200, and
  the chip at its own 432. test/tb.v has a one-bit wire for output 0, because
  the sink waits for a falling edge and cocotb gives one only on a one-bit
  signal. The library is not patched. I asked for the check and set the rules.
  Claude wrote the test.
- **It agrees with our tests on every byte and checks less than the model.** The
  sink reads each bit once, in the middle, and never looks at the start bit or
  the stop bit. A stop bit of 5, 6 or 7 ticks and a start bit of 7 or 9 ticks
  pass it, and tests/test_model.py rejects all five. Bit lengths are still shown
  only by the model.
- **The UART rate is checked to about 5 % and no closer. Open.** uart_tx.s with
  CLKDIV 52 or 57 in place of 54, about 4 % fast and 5 % slow, passes every test
  in the repository, the two outside tools included. So does uart_rx.s with
  CLKDIV 52 or 55. Our own tests give both ends the same clocks per bit, so they
  cannot see the rate at all.
- **uart_rx.s takes an unending stream only from a sender at most 1.27 % faster
  than the chip. Open.** The program is back at its WAIT 79 ticks after it saw a
  start bit, and a frame at the chip's own rate is 80 ticks. With CLKDIV 54 a
  back-to-back sender must take at least 4266 clocks per frame. At 4260 clocks
  the first wrong byte comes after about 20 bytes, and at 4265 after more than
  100, so a short test hides it. With one idle bit between bytes the sender may
  be 4.35 % fast. A sender may be 5.26 % slow in both cases. The model and the
  RTL agree at every one of these limits. The planning session saw the limit
  first and Claude measured it. The program is unchanged.
- **sigrok's decoders read all three buses off the chip's pins.**
  test/test_sigrok.py records the pins of a bus once per clock into a VCD file
  under test/output/ and runs sigrok-cli 0.7.2 on it, with the uart, spi and i2c
  decoders of libsigrokdecode 0.5.3. It covers both UART lines at 115200 baud,
  the SPI master in all four modes with MOSI wired to MISO, the SPI target with
  the controller from cocotbext-spi, an I2C write to a target that stretches the
  clock, the same address on an empty bus, and the I2C read with a repeated
  START. Everything the decoders print is compared with tables in the test, and
  stderr must be empty. The exit code is not used: a wrong channel name still
  exits with 0. On the programs as shipped sigrok agrees with our decoders and
  the model.
- **sigrok checks values and framing, not timing.** It sees one level per clock,
  through a VCD writer that is our own code. It has no rule for the length of a
  bit, for a margin or for when a line may move. Its spi decoder uses only the
  edge it samples at and does not look at the level SCK idles at, so the test
  reads that level from the samples itself. Its i2c decoder has no warnings.
  Timing stays with the model. The tables hold the wording of libsigrokdecode
  0.5.3, so another version can fail them without a chip bug.
- **No test tells when an SPI master program reads MISO. Open.** Every SPI
  master test, ours and the new one, wires MOSI to MISO, and the mode 0 and mode
  2 programs hold MOSI over both edges of SCK. So the mode 0 program passes as
  mode 1, and the mode 2 program as mode 3, in all 105 Python tests and all 40
  chip tests. A device that answers on MISO in the mode under test would tell
  them apart. That is not built.
- **i2c_master.s does not stop cleanly when a NACK leaves bytes of the frame
  unsent. Open.** Claude's report found that after a NACK on a two-byte write
  the program sends a stray START and holds the bus low. The second review found
  it is worse: the bytes left over go out as a new frame, so a leftover byte is
  sent as an address. The program's header says it halts with the bus free, and
  it does not. The program is unchanged.
- **The gate-level job skips the sigrok tests.** It installs
  test/requirements.txt only, so sigrok-cli is not there and the eight tests
  show as skipped. The test workflow installs sigrok-cli with apt. The UART
  module adds 6.0 ms of simulated time to the gate-level run, about six minutes.

## 12-06-2026 (every wait in the chip tests bounded)

- **No wait without an upper bound in a chip test is now true of the whole chip
  suite.** This closes the item left open on 12-05. The four pop-until-empty
  loops in test/test.py stop one byte past the most that may be there, and every
  test in test/test.py and test/test_spi_cocotbext.py has a timeout of about
  three times its passing time. A receiver that never stops pushing fails six
  tests in 48 seconds where the suite hung before.
- **The I2C read test has a 4 ms timeout, not 3.** The test gives its own
  message for a stuck round, and with the pump stuck in the last round that
  message comes at 3.39 ms. A 3 ms limit would replace it with a bare timeout.
- **A message that must show popped bytes is a string, not a list.** cocotb cuts
  a list used as an assertion message to its first six items, so an extra byte
  at the end was invisible. Other list messages in test/test.py, such as (rtl,
  ref), are still cut. That is left as it is.

## 12-06-2026 (the four findings of 12-05 fixed)

- **uart_rx.s is back at its WAIT 77 ticks after it saw a start bit.** It was
  79, and a frame is 80. The PUSH now sits directly above the WAIT, so one
  instruction runs between the stop-bit check and the WAIT, not two, and the
  first delay is one tick shorter. Counted from the tick at which the WAIT saw
  the start bit: data bit k is read at tick 11 + 8k, the stop bit is checked at
  tick 75 and the PUSH runs at tick 76. Before: 12 + 8k, 76 and 77. Still 9
  words. The layout is the planning session's. Claude counted the ticks in the
  listing and in a trace of the model.
- **Back to back the receiver follows a sender 3.90 % fast to 4.00 % slow.**
  Before: 1.27 % fast and 5.26 % slow. A sender whose bit is b clocks long is
  received whole at every alignment when 10 b >= 77 CLKDIV and 9 b <= 75 CLKDIV.
  With an idle bit between bytes the first rule is 9 b >= 68 CLKDIV, 5.88 %
  fast. Claude measured it in the model with the host paced. At CLKDIV 8, all 8
  alignments: whole at 62 to 66 clocks per bit, bytes lost at 61 and 67; with an
  idle bit whole at 61 to 66, lost at 60 and 67. At CLKDIV 54, all 54
  alignments: whole at 416, 417, 449 and 450, lost at 415 and 451; with an idle
  bit whole at 408 and lost at 407. tests/test_uart_tolerance.py pins the eight
  edges at CLKDIV 8 and the four back-to-back edges at CLKDIV 54. This closes
  the 1.27 % item of 12-05.
- **The first delay is [9], between two alternatives.** The planning session
  gave [10] as 2.56 % fast and 5.26 % slow, and [8] as 5.26 % fast and 2.70 %
  slow. [9] leaves nearly the same room on both sides. Claude did not measure
  those two windows. It ran both versions against the new tests. [10] loses
  bytes at 62 clocks per bit at CLKDIV 8, at 416 at CLKDIV 54, and on the chip
  from a sender 3 % fast. [8] loses them at 66, at 450, and from a sender 3 %
  slow.
- **The UART rate is pinned.** uart_tx.s as shipped must put bits of exactly 432
  clocks on TX, in the model and on the chip. Both programs must carry the same
  CLKDIV, and a table says 115200 baud at 50 MHz within 0.5 %. CLKDIV 53 or 55
  in either program now fails a test. For uart_rx.s only the model tests fail:
  the chip tests pass, because the library's bit of 434 clocks is inside the
  window either way. This closes the 5 % item of 12-05.
- **On the chip the receiver is tested with a sender 3 % off.** UartSource from
  cocotbext-uart 0.1.4 sends 24 bytes back to back with a bit of 1242 ns and 24
  with a bit of 1319 ns to a chip at CLKDIV 8, whose bit is 1280 ns. The old
  program lost bytes from the second byte of the fast stream on.
- **Two rates measured in a scratch copy only, for the 50 or 60 MHz choice.**
  400 bytes back to back, four alignments each. At 50 MHz and CLKDIV 54 with a
  sender at 117,647 baud, exactly 425 clocks per bit: the old program went wrong
  at byte 7 to 9 and the new one received all 400. At 60 MHz and CLKDIV 33 with
  a sender at 230400 baud, 260.42 clocks per bit against the chip's 264: the old
  program went wrong at byte 25 to 33 at every alignment and the new one
  received all 400.
- **i2c_master.s halts after a NACK that leaves bytes unsent. It is 32 of 32
  words.** Behind the STOP it now has JMP !Y, frame and then a jump to itself. Y
  counts the bytes of the frame not yet pulled, and JMP Y-- decrements only when
  it jumps. So Y is 0 after a complete frame and after a NACK on the last byte,
  and the program takes the next frame. After a NACK with bytes left it stays
  behind the STOP with the bus free, 0xFF in the RX FIFO and the unsent bytes in
  the TX FIFO, until the host issues CLR. Before, the next byte was taken as a
  byte count: a two-byte frame on an empty bus gave a second START and held both
  lines low, and a three-byte frame sent its third byte as an address.
  Acknowledged frames keep every bus edge on the same clock as before, and three
  in a row go out with no CLR. The change is the planning session's. Claude
  checked the reasoning about Y against docs/isa-v0.md and a trace. The program
  memory is now full. This closes the NACK item of 12-05.
- **i2c.decode() raises on a START with no STOP after it.** It used to drop the
  open transaction, which is why our own tests never showed the stray START. No
  existing test relied on that.
- **When an SPI master program reads MISO is now tested. The programs are
  unchanged.** tests/test_spi_master_miso.py puts a simulated device of our own
  on each program. It puts each MISO bit on the line T clocks after the edge
  that moves SCK. The host reads right for every T up to 5 CLKDIV - 2 clocks in
  modes 0 and 2 and up to 4 CLKDIV - 2 in modes 1 and 3, and wrong one clock
  later: 3, 8 and 18 clocks, and 2, 6 and 14, at CLKDIV 1, 2 and 4. At 50 MHz
  and the shipped CLKDIV 1 a device has 60 ns or 40 ns to answer, in the model,
  before any pad or board delay. The same file requires SCK to stay at its
  active level for exactly 3 ticks and idle for at least 3. The limits are the
  planning session's. The tests pin every T up to each limit and the first one
  past it.
- **A second opinion on the SPI master programs from cocotbext-spi 0.6.2.**
  test/test_spi_master_cocotbext.py runs each program on the chip at CLKDIV 1
  and 4 against a device this project did not write: SpiSlaveLoopback for mode
  0, and the package's models of the DRV8304, ADS8028 and ADXL345 for modes 1, 2
  and 3. Each test reads a value the device holds and writes one that is read
  back through the model's own accessor. The expected values come from the
  models' source. test/tb.v has one-bit wires for outputs 2 and 3, because the
  device waits for edges of CS and SCK. This closes the MISO item of 12-05.
- **What the outside devices cannot see.** They answer on the SCK edge itself,
  so they say nothing about how long a device may take, and a mode 0 program
  that reads MISO one tick early passes them. They have no rule for set-up,
  hold, the length of an SCK pulse or the gaps around CS. The loopback ignores
  the level SCK idles at, so the mode 0 test reads that level from the pins with
  our own code. At CLKDIV 4 the mode 0 program also reads a mode 1 device right,
  and the mode 2 program a mode 3 device. Only CLKDIV 1 tells them apart. The
  time from reset to a program's first instruction, when all outputs are 0 and
  CS reads as selected, is not covered.
- **Still not checked.** The bit lengths between the edges of the receiver's
  window at CLKDIV 54. The idle-bit edge at CLKDIV 54 is measured and not in a
  committed test. A halt after every I2C frame fails three model tests and no
  chip test, because no chip test sends a second frame without a CLR. Whether 40
  ns and 60 ns suit a real SPI device behind a pad and a board is open. Gate
  level was not run.
- **Cost.** The Python suite went from 11.7 s to 19.6 s. The new chip tests add
  2.80 ms of simulated time and existing ones grew by 0.13 ms, to 21.50 ms in
  all.

## 12-07-2026 (clock kept at 50 MHz)

- **The clock stays at 50 MHz.** I had left this open since the trial/60mhz run
  of 12-03, and decided it today after Claude laid out the tradeoffs.
- **Both clocks close timing on the same layout.** Worst setup slack in the slow
  corner is 7.60 ns of the 20 ns period at 50 MHz, and 4.26 ns of 16.66 ns at 60
  MHz. Hold slack is 0.08 ns at both.
- **For 60 MHz:** about 20 % more top speed (SPI controller SCK 10 MHz against
  8.33 MHz, SPI target SCK 4.29 MHz against 3.57 MHz), and 460800 and 921600
  baud with the 8-tick UART programs, though 1.73 % off.
- **Against 60 MHz:** Tiny Tapeout has only estimates for the pads on this
  process, about 10 ns round trip and no measured silicon. After that estimate
  an SPI device has about 40 ns (modes 0 and 2) or 23 ns (modes 1 and 3) to
  answer at the fastest divider, against 50 and 30 ns at 50 MHz. 230400 baud
  lands 1.36 % slow, against 0.47 % fast at 50 MHz. Switching would change
  CLKDIV in 6 of the 12 programs, retime the WS2812 program, and touch about 10
  test files and the docs.
- **No protocol I have built or planned, and none the competition page names,
  needs 60 MHz.** CAN, low-speed USB and 10 Mbit Ethernet fit at neither clock.
  So the extra speed buys nothing I can show, and 50 MHz keeps more margin for
  pads nobody has measured yet.
- **Everything verified so far was measured at 50 MHz and stays true:** the UART
  receive window of 416 to 450 clocks per bit, the SPI device tests and the
  gate-level run. The test benches already run at 20 ns, so no gate-level clock
  change is needed.
- **Gate level has now run in CI on the fixes of 12-06:** 46 tests, 38 passed,
  and the 8 sigrok tests skipped, as expected there.

## 12-08-2026 (I2C checked against Microchip's 24LC256 model)

- **The two I2C programs now run on the RTL against a device this project did
  not write.** test/tb_eeprom.v puts Microchip's Verilog model of the 24LC256
  EEPROM on pads 8 and 9, and test/test_i2c_eeprom.py runs programs/i2c_master.s
  on engine 0 and programs/i2c_pump.s on engine 1 against it. In test/: make
  UNIT=eeprom COCOTB_RESULTS_FILE=results_eeprom.xml. Six tests give eight
  results, all passing on the unchanged programs, in 25.6 ms of simulated time
  and 100 s here. Every expected value is in a table in the test or follows from
  the two program headers, docs/i2c-read-brief.md and the datasheet.
- **The EEPROM model is Microchip's and is not in the repository.** Its header
  reserves all rights and allows use with Microchip products only, so it is not
  ours to pass on. It belongs at test/vendor/24LC256.v, which .gitignore covers.
  Where to get it: https://www.microchip.com/en-us/product/24LC256. The tests
  were written against the file with sha256
  d403d5325b5625c4de8517881ad0ceff60fd80a42131c894beda871d470ad0a9. Without the
  file the bench is built without the device and all eight results are skipped.
  CI runs it that way, so CI shows only that the bench and the test module still
  build.
- **It checks no timing.** The EEPROM model has nine timing checks, and Icarus
  Verilog 12.0 runs none of them, with or without -gspecify. Claude ran both
  programs at CLKDIV 2 against it both ways and read the whole log: no timing
  message. There i2c_master.s holds SCL high for 280 ns against the EEPROM
  model's limit of 600 and low for 240 ns against 1300. Two changed programs
  with a timing fault pass all eight results: a master whose SCL is high for two
  ticks of the twelve, which the planning session counts as 480 ns at CLKDIV 12,
  and a pump that reads SDA just after it pulled SCL low. The first fails 8
  tests in tests/test_probe.py and the second 12 in tests/test_i2c_read.py, so
  timing stays with the model tests.
- **What it does check.** Bytes and their order, both address bytes, a full page
  of 64 bytes with the host pausing in the middle, the roll-over inside the last
  page and from the last cell to cell 0, a device that is deaf for its 5 ms
  write cycle (the 0xFF marker, the halt with three bytes unsent, the first ACK
  5.047 ms after the STOP), an address nobody answers, an address-only frame and
  a current address read. In a scratch copy 11 of 13 changed programs fail at
  least one of the eight results, and so does each of 3 changed host sequences
  and 7 wrong bench settings. The two programs that pass are the two timing
  faults above.
- **The device answers late, and no other test gives the I2C target a delay.**
  Every SDA edge of the EEPROM model came exactly 900 ns after the SCL fall. A
  pump that reads SDA before it lets SCL go passes all 150 Python tests and all
  46 chip tests, the two sigrok I2C tests included, and fails five of the eight
  results here. The variant is the planning session's, and Claude ran it. CI has
  no EEPROM model, so that pump still passes everything CI runs. This gap is
  open.
- **The write cycle is shortened in seven of the eight results.** Each test but
  busy_device_refuses sets the EEPROM model's tWC from 5 ms to 100,000 ns
  through the simulator, for run time only. Measured: a new tWC holds for cycles
  that start after it, a running cycle keeps its full time, and the memory
  changes at the end of the cycle.
- **The bench fills the memory with 0xFF.** The cells of the EEPROM model start
  as X. 0xFF is what an erased part reads, and the fill is the bench's choice.
  With the fill left out all eight results fail on an X.
- **A quirk of the EEPROM model shapes the polls.** After a write that stored
  data, a write control byte it acknowledges, followed directly by a STOP,
  starts another full write cycle. Claude saw it for a one-byte frame of
  i2c_master.s and for a pump poll that ends in a STOP. As the planning session
  reads the datasheet, a real part would not do that. So a poll in the tests
  never ends in a STOP, and i2c_master.s never polls: between its frames a test
  waits on the EEPROM model's WriteActive through the simulator. That an
  address-only frame ending in a STOP starts no write cycle rests on the EEPROM
  model as well.
- **Its other limits as a check.** It never stretches SCL, so the WAIT PIN SCL
  path stays with our Target. Its edges are ideal. 900 ns and 5 ms are the
  datasheet's maximum values and the only ones it has. It reacts to its own SDA
  edges: below CLKDIV 8 for i2c_master.s and 7 for i2c_pump.s SCL is low for
  less than 900 ns, the device's ACK edge falls while SCL is high, and the
  EEPROM model takes it for a START. Measured in scratch: frames stored at
  CLKDIV 8 to 12 and not at 2 to 7, reads right at 7 to 10 and wrong at 2 to 6.
- **Bus times at the 400 kHz dividers are our own measurement on ideal edges,
  not a check made by the EEPROM model.** At CLKDIV 12 for i2c_master.s and 10
  for i2c_pump.s, in ns, with the EEPROM model's limit in brackets: SCL low 1440
  and 1400 (1300), SCL high 1440 and 1400 (600), START hold 1200 and 1200 (600),
  STOP set-up 1440 and 1400 (600), repeated START set-up 1600 for the pump
  (600), bus free 1920 for the master with the next frame waiting (1300), the
  chip's SDA edges at least 960 and 200 before the next SCL rise (100). The
  device's edges come at least 540 and 500 ns before the next rise.
- **One test was tightened after the first run of the variants.** A pump whose
  START does not let SDA go first passed all eight results, because no transfer
  gave START with SDA held low. The current address read now gives START twice,
  and that pump fails it.

## 12-09-2026 (both I2C programs checked against a target that answers late)

- **Our own I2C target can now answer late, and both I2C programs pass against
  it unchanged.** This closes the item left open on 12-08. Target in
  mockingbird/i2c.py takes a delay in clocks: its level is on SDA 1 + delay
  clocks after SCL falls. By the I2C specification, SDA may change at any time
  while SCL is low, and a device may hold SCL low as long as it needs, so a
  program may look only while SCL is high (UM10204 rev. 7, sections 3.1.3, 3.1.9
  and 4.2.2).
- **16 new Python tests and one chip test, 166 and 47 in all.** Two test the
  delay itself. 14 in tests/test_i2c_late_target.py run both programs against
  the longest data valid time of table 11 plus the 50 ns of the margin rule, at
  their four dividers; at CLKDIV 4 against every delay that still puts the level
  on SDA before SCL is high, with SCL rising at once and 32 clocks slow; and
  against the last such delay with SCL 512 clocks slow to rise. The chip test,
  i2c_read_from_a_late_target_matches_model in test/test.py, runs the read on
  the RTL at CLKDIV 10 with a delay of 48 clocks, 980 ns.
- **One fixed delay would not have been enough.** In scratch copies Claude ran
  19 broken versions of the two programs. 13 of them, five of the write program,
  passed all 150 Python tests and the seven chip tests that load an I2C program
  before this change. All 19 fail at least one new test. The chip test with its
  one delay fails 2 of the 13 and the EEPROM model 1. The test with the 512
  clocks is Claude's addition: a look 9 ticks after the SCL release that does
  not wait for SCL passed everything else.
- **Still not checked.** A look that does not wait for SCL passes if it comes
  more than 128 ticks after the release. Every edge is ideal and only comes
  late. The tests at CLKDIV 4 take the SCL low time from a table, 7 ticks for
  the pump and 6 for the write program, so a correct program with another count
  fails until the table is changed. The chip test runs the pump only, and gate
  level has not run it yet.

## 12-10-2026 (64 words and 16-byte FIFOs: trial runs and the decision)

- **64 words of program memory first, then 16-byte FIFOs.** Two changes to the
  chip in that order, each dropped if it is not merged and hardened by 12-27. I
  write the RTL, Claude Code the tests. This reverses "DEPTH stays 32" of 11-29
  and 12-02: the competition page favors designs that make the most of the area,
  and cells fill under a third of the core. No shipped program needs more than
  32 words today. The JMP of 11-20 is page-relative, so no encoding changes. A
  far jump (MOV PC) and PEEK read-back are not decided.
- **Two trial branches came first.** trial/depth64 (commit 16ef274) gives each
  engine 64 words of program memory, and trial/depth64-fifo16 (commit 5127424)
  adds 16-byte FIFOs on top. The edits are throwaway and Claude Code's, not
  mine, and neither branch is merged. src/config.json is unchanged.
- **Both hardened and passed every check.** Standard cells fill 54.9 % of the
  core at 64 words and 63.2 % with the FIFOs, against 31.7 % for main in the
  same flow: 38,382 and 45,011 cells against 23,440, of them 4,906 and 5,738
  flip-flops against 2,866. At global placement the figures are 48.2 % and 55.0
  %, under the target density of 60. No setup or hold violations in the three
  corners and no congestion in routing. DRC and LVS are clean, the antenna
  violations are repaired and precheck passes.
- **Timing hardly moves.** The highest clock the flow reports for the slow
  corner is 76.5 MHz for main, 75.9 MHz at 64 words and 74.7 MHz with the FIFOs,
  periods of 13.1, 13.2 and 13.4 ns against 20. The worst slack per corner, the
  hold slack and the longest path are in the runs' reports and were not read.
- **New warnings.** Main has none. At 64 words there are 3 max-slew violations
  in the slow corner and 5 max-cap violations in every corner. With the FIFOs
  there are 7 max-slew violations in the slow corner. The nets were not looked
  at, and a real change has to clear or explain them.
- **Tests.** At 64 words all 166 Python, 16 engine and 48 chip tests pass. With
  the FIFOs the 16 tests written for 4 bytes fail as marked and nothing else
  does. The gate-level run agrees, with the 8 sigrok tests skipped as on main.
- **Run time.** 2 h 54 m and 2 h 23 m in all against 2 h 10 m for main, with 51
  and 47 m of gate-level test instead of 20.
- **The flow changed under main again.** Between main's runs of 12-07 and 12-08,
  with no change under src/, LibreLane went from 3.1.0.dev8 to 3.1.0rc1. The
  same sources now give 23,440 cells instead of 22,689, 31.7 % of the core
  instead of 31.6 %, and a worst setup slack in the slow corner under 7 ns where
  it was 7.60.

## 12-11-2026 (program memory is 64 words)

- **Each engine now has 64 words of program memory, in two pages of 32.** This
  is the first of the two changes decided on 12-10. I wrote the RTL: 15 lines in
  src/engine.v and src/project.v make PC, START and PTR 6 bits wide and the
  memory 64 words. JMP keeps its page and MOV PC stays reserved, so no encoding
  changes. The rules for the two pages are in docs/isa-v1.md.
- **Tests.** 171 Python, 16 engine and 48 chip tests pass, and the 8 results
  against the EEPROM model pass here. New are five Python tests, one engine test
  and one chip test, all Claude Code's. In scratch copies it ran seven broken
  versions of my edit and two broken models, and each fails at least one new
  test. Two chip tests that load a full memory were down to 1.8 and 1.7 times
  their passing time, so their timeouts went from 3 to 5 ms and from 1 to 2 ms.
- **Hardened, and the layout is the trial's.** The run of isa/depth64 gives the
  same tool messages, cell counts, wire lengths and clock table as the run of
  trial/depth64 on 12-10, whose logic is the same. Cells fill 54.9 % of the
  core: 38,382 cells, of them 4,906 flip-flops. No setup or hold violations and
  no congestion; DRC, LVS, antenna and precheck pass. Gate level ran 48 tests:
  40 passed and the 8 sigrok tests were skipped. The run took 2 h 51 m.
- **Slack, left open on 12-10.** Worst setup slack in the slow, typical and fast
  corners is 6.831, 11.629 and 13.546 ns at 64 words, against 6.936, 11.675 and
  13.534 ns for main. The FIFO trial gave 6.618, 11.505 and 13.900 ns. Worst
  hold slack is in the fast corner: 0.119 ns, against 0.117 for main. The
  longest path in the slow corner runs from bit 0 of engine 1's PC to uo_out[2]
  and arrives at 13.67 ns.
- **The warnings stay, and are explained.** As in the trial there are 5 max-cap
  violations in every corner and 3 max-slew violations in the slow corner. The
  max-cap nets are five branches of the buffer tree that carries host data to
  the memory write multiplexers, each driven by a buf_1 at 0.304 to 0.341 pF
  against a limit of 0.300; two of them carry 11 and 26 antenna diodes. The
  max-slew violations are the three pins of one net, driven by a nor4_1, at
  2.558 ns against 2.507. The slack above is computed with these loads.
  src/config.json stays as it is: MAX_TRANSITION_CONSTRAINT and
  MAX_CAPACITANCE_CONSTRAINT would tighten the final check together with the
  repair, and the repair runs before routing and the diodes add this load. This
  closes the two items left open on 12-10.

## 12-17-2026 (FIFOs are 16 bytes)

- **Every TX and RX FIFO now holds 16 bytes.** This is the second of the two
  changes decided on 12-10. I wrote the RTL in src/fifo8.v: sixteen named
  registers, a mux on the read pointer and 5-bit pointers behind the same ports,
  so nothing else under src/ changes. The stored bytes have no reset, as before:
  the chip uses rdata only while the FIFO is not empty.
  docs/flexibility-probe.md keeps its version 0 figures, with a dated note.
- **A bench for the FIFO alone.** The chip looks at the flags first, so it never
  pushes into a full FIFO or pops an empty one, and no chip test gives one FIFO
  a push and a pop in the same clock. In the planning session's scratch copy
  four of eleven broken FIFOs passed every chip test. test/test_fifo.py drives
  fifo8 against a queue in six tests, with make UNIT=fifo and in CI, and all
  eleven broken versions of my FIFO fail it.
- **The tests written for 4 bytes.** Sixteen tests failed with my RTL, the ones
  the planning session had named. They now take their sizes from isa.FIFO_DEPTH,
  and a model and a FIFO that hold 8 bytes fail the fifteen that use one. Fewer
  tests fill a FIFO now, 20 Python and 13 chip against 38 and 19, and where that
  was the point it is back: an SPI target frame of 16 bytes each way, in the
  model and in a new chip test, and a UART burst of 19 bytes that must see a
  push refused after more than 16.
- **Totals and timeouts.** 171 Python, 6 FIFO, 16 engine and 50 chip tests pass,
  and the 8 results against the EEPROM model pass here. Ten timeouts follow the
  three-times rule. The two I2C pump tests get 12 and 5 ms in place of 4 and 3,
  for the reason of 12-06: pump_read's bound on a stuck round grows with
  FIFO_DEPTH, and its own message would now come at 10.49 and 3.28 ms (computed
  from the loop bound, not run).
- **Hardened.** Cells fill 64.1 % of the core, against 54.9 % at 4 bytes and
  63.2 % in the trial, whose FIFO was not mine: 45,761 cells, of them 5,706
  flip-flops, 100 more for each of the eight FIFOs. Worst setup slack in the
  slow, typical and fast corners is 6.513, 11.465 and 13.631 ns, against 6.831,
  11.629 and 13.546 ns at 4 bytes, and worst hold slack is 0.120 ns. The longest
  path in the slow corner runs from bit 3 of engine 3's PC through its program
  memory and decode to the flip-flop that drives uio_out[6]. No congestion; DRC,
  LVS, antenna and precheck pass. Gate level passed 42 tests and skipped the 8
  sigrok tests.
- **The warnings are not in the FIFOs.** The run counts 19 max-slew violations
  in the slow corner (3 at 4 bytes, 7 in the trial) and 2 max-cap violations (5
  at 4 bytes). The reports, read on 12-18, put the 19 pins on seven nets: five
  in the read and decode of the program memories of engines 1, 2 and 3 and two
  in engine 3's pc + 1. Each has one weak gate as its driver, at 2.523 to
  3.741 ns against a limit of 2.507, and the worst is on the longest path above,
  so that slack is computed with it. The max-cap nets are the first buffer of
  host data bit 6 and a branch of engine 3's pc[0], at most 0.311 pF against
  0.300. The count has grown with the fill: no net at 31.7 %, one at 54.9 %,
  seven now. As on 12-11 the repair after placement found none of them, and
  src/config.json stays as it is for the reason given then. The reports also
  count 7 nets with 9 loads against a fan-out limit of 8, which the flow does
  not check.

## 12-18-2026 (I2C target and MDIO controller, programs by Claude)

- **Two programs written by Claude.** After the freeze I picked SWD run by the
  engine as the extra protocol I write myself. I asked Claude to write two more
  with no involvement from me, an I2C target and an MDIO controller, proved to
  the standard of my own programs. Both are marked as Claude's in the program
  header, in docs/flexibility-probe.md and in docs/ai-use.md. No RTL changed.
- **I2C target, probe row 16.** programs/i2c_target.s is 63 of the 64 words.
  It answers one 7-bit address, puts each address byte and the bytes written in
  the RX FIFO, sends TX FIFO bytes on a read, and holds SCL low instead of
  dropping a byte. SCL must be the pin after SDA. Two limits are measured by
  tests, each put right by CLR: a START or STOP inside a byte of a write is not
  seen, and a read ends only with a NACK, so a read left without one makes the
  target hold SCL low for the whole bus once its TX FIFO is empty.
- **MDIO controller, probe row 17.** programs/mdio_controller.s is 29 words;
  mockingbird/mdio.py builds clause 22 reads and writes. MDC is at most
  1.67 MHz at CLKDIV 6.
- **Tests.** On this branch, which carries the two programs on top of the random
  tests of 12-20, 318 Python, 17 engine, 6 FIFO and 56 chip tests pass; the 8
  EEPROM results are skipped as in CI. New are 147 Python and 5 chip tests, with
  every bus time 50 ns inside its limit. Outside checks on the RTL:
  cocotbext-i2c's controller, and sigrok's i2c and mdio decoders. In scratch
  copies 30 broken versions of the target and 20 of the controller each fail a
  test.
- **Cost.** The chip bench simulates 37.54 ms instead of 32.49. The estimate
  here was 8 more minutes of gate level per push; the first gate-level run, on
  12-20, took 626 s for the five new tests, about 10 minutes.
  test/requirements.txt adds cocotbext-i2c 0.1.2 and test/tb.v two one-bit nets
  for it.
- **Still not checked.** Gate level (the first run is this push), real devices,
  pads and 60 MHz; no spike filter on the inputs; a PHY other than Claude's own
  model; clause 45; the 160 ns MDC high and low limit in a second source.

## 12-20-2026 (random tests of the RTL against the model)

- **Two random tests now step the RTL beside the Python model and compare them
  on every clock.** test/test_engine_random.py drives src/engine.v alone: 8
  seeds, 192 random programs, 96,384 clocks. test/test_random.py drives the
  whole chip through the host port's pins, with random programs on all four
  engines, random host frames, links, inputs and resets, and compares every
  output pin and every reply bit, and at RTL the registers inside. Claude wrote
  both; nothing under src/ or mockingbird/ changed. The RTL and the model agreed
  on every clock, except for finding 1, which the test keeps out.
- **Counts and runs.** The tests count 232 and 106 cases on the model's side,
  and a count under its minimum fails the test. The chip bench runs one seed:
  149,000 clocks, 639 frames and 3 resets in 2.980 ms. CI's test job adds three
  seeds at RTL: 750,000 clocks, 3,237 frames and 20 resets in 15.000 ms.
- **Broken versions.** In scratch copies Claude ran 93 versions of the RTL with
  one fault each; none is in the repository. 42 pass every test I had, the
  EEPROM ones included. The random chip test fails 41 of those from the pins
  alone, and the engine test fails all 36 broken engines. The one left removes
  the reset of the input synchronizer, which no host can see that keeps CS high
  through a reset; that rule is now in the spec. The default run alone misses
  two of the 93 that the long run catches.
- **Finding 1: CLKDIV lowered on a running engine.** If the new CLKDIV is not
  above the divider's count, the RTL ticks again only when its 16-bit count has
  wrapped, 65,387 clocks later in the probe, and the model never. I leave the
  RTL as it is and state the limit: write CLKDIV to a stopped engine, or follow
  it with a CLR. The random test writes CLKDIV to stopped engines only.
- **Finding 2: SCK high and low times.** The spec gave only a period of 8
  clocks. With SCK high for 1 clock or low for 2 the reply comes one bit late; 2
  and 3 pass in simulation. The spec now asks for 4 high and 4 low, the fastest
  any test drives.
- **Finding 3: host command 5.** Version 0 reserved it for PEEK and the RTL
  ignores it. Version 1 now says so: ignored, like 6 and 7.
- **Finding 4: a PROG frame at a reset.** The memory write has no reset, so a
  PROG whose command falls on the first clock edge of a reset still writes its
  word, while PTR is reset. The planning session found it on 12-20 in
  src/project.v. The random bench expected the word lost, and no fixed seed puts
  a reset there. With resets forced onto that clock in a scratch run the RTL
  wrote six words of six. The spec now says it, and three lines in the bench
  follow it; both runs give the same totals as before.
- **Rules the spec did not state.** The chip test took the exact clock of
  everything the host port does from src/project.v. docs/isa-v1.md now has it,
  counted from the clock edge that samples an SCK rise: status at edge 3 after
  the 8th, the command at edge 3 after the 24th, an instruction at that edge
  still under the old registers, CLR one clock after RUN, reset by one clock
  edge with program memory kept, PC 0 after reset with START loaded only by CLR,
  and five rules between src/engine.v and the rest of the chip.
- **Hardened, and the layout is main's.** With nothing changed under src/ the
  run repeats main's of 12-18 in every figure read: 64.1 % of the core, 45,761
  cells, the same clock table and the same 19 max-slew and 2 max-cap violations;
  precheck passes. Gate level ran 51 tests: 43 passed, the random run among them
  with every count met, and the 8 sigrok tests were skipped. The run took
  2 h 39 m.
- **Cost.** The chip bench simulates 32.493 ms instead of 29.513, the long run
  adds 197 s to CI's test job, and at gate level the random run takes 572 s of
  52 minutes.
- **Still not checked.** A reading of the spec that the model and the RTL share;
  host timing outside the limits and a host that clocks through a reset;
  glitches on an input; CLKDIV written to a running engine and a divider count
  that wraps; gate level beyond the default run; and no test in the repository
  puts a reset on the clock of finding 4.

## 12-21-2026 (SWD host program; my first program in two pages)

- **programs/swd.s makes the chip the host of a Serial Wire Debug link.** This
  is row 8 of docs/flexibility-probe.md, judged on 11-23 on paper as a
  host-driven bit pump. The program does more: the host sends N, N + 1 raw bytes
  and T, and the engine turns the line around, reads the acknowledge and runs
  the data phase itself. T 1 is a read and any other T but 0 a write. The host
  computes both parities and sends line resets and idle cycles as raw bytes. 64
  words in both pages, 6 of them NOP, CLKDIV 3, START 10. No RTL changed.
- **Pins and rate.** SWCLK is output 6 and SWDIO pad 12, two pins no other
  program uses, so SWD runs beside any of them. Bytes go out at 4.17 MHz and are
  read at 1.67 MHz.
- **The timing rules are partly our own.** Arm's architecture specification
  gives no times for SWD. The brief takes the table of Arm's DSTREAM probe guide
  (100956, table 2-2) with the 50 ns of 11-25: 3 clocks each for SWCLK high,
  SWCLK low, set-up and hold. How late a target may answer is in no table, and
  the 400 ns the tests go up to is Claude's choice. Measured in clocks, the same
  at every delay from 0 to 400 ns: high 6, low 3, set-up 6, hold 6, SWDIO let go
  6 before the target drives and driven again 39 after its last edge (23
  needed), a target bit taken 25 after the edge before it (23) and 5 before its
  own (3).
- **Tests.** 31 model tests of the program against a simulated debug port,
  mockingbird/swd.py, that counts every edge and reports two drivers on SWDIO,
  and 41 tests of the port and its decoder. Three chip tests: the session clock
  for clock with the model, SWD beside UART on a second engine, and sigrok's swd
  decoder reading the chip's run back. And a bench of 10 tests with OpenDAP's
  debug port in Verilog (test/opendap/, CC0, commit 0fdf995, eight lines changed
  so that Icarus 12 builds it): the wake-up from dormant, packets back to back,
  WAIT, FAULT, ABORT and a CLR in mid read, with OpenDAP answering at once and
  400 ns late. 390 Python, 17 engine, 6 FIFO, 59 chip and 10 OpenDAP tests pass.
- **Why the port is strict.** The planning session's first scratch program read
  with 45 clock edges where the protocol has 46. Its own lenient port and
  sigrok's decoder passed it; OpenDAP refused the packet after it. Of 37 broken
  versions of Claude's scratch programs all fail a test, and sigrok's decoder
  alone catches 12. Of 34 broken versions of my program 25 fail, and the other 9
  still meet every number of the brief: they are spare ticks.
- **Cost.** The chip bench simulates 40.86 ms instead of 37.54. The two new
  tests that run at gate level add 2.13 ms, an estimated 4 to 5 minutes per
  push. The OpenDAP bench is one more step of CI's test job, 121 s here.
- **Corrected in place.** The Cost bullet of 12-18 estimated 8 more minutes of
  gate level for the tests of that day; the run of 12-20 took about 10.
- **Still not checked.** Gate level (the first run is this push), a real
  microcontroller, pads. The simulated port is ours, and OpenDAP is unfinished
  work by its own readme. Overrun detection and multi-drop SWD are not
  supported.

## 12-22-2026 (JTAG and PS/2 run on the chip; 10 MHz JTAG qualified)

- **Rows 7 and 9 of docs/flexibility-probe.md are proved on the chip.**
  programs/jtag.s and programs/ps2_rx.s had one model test each since 11-23.
  Each now has model tests that pin what it does and where it stops, and a chip
  test in the default list with sigrok's decoder on the recorded wires. No
  program word and nothing under src/ changed. Both rows go from "leave" to
  "proved".
- **JTAG against a TAP nobody here wrote.** test/hazard3/ holds the JTAG debug
  transport module of Luke Wren's Hazard3 (Apache-2.0, commit 8af9929,
  unchanged). On the RTL the program reads its IDCODE and DTMCS, writes and
  reads registers through the DMI and shifts through BYPASS, with TDO at once
  and late: 21 tests, make UNIT=jtag.
- **10 MHz JTAG is for a target with no delay.** At CLKDIV 1 TDO has to be on
  the pin less than 40 ns after TCK falls, because an IN takes the level of two
  clocks before. That is under the 50 ns of 11-25 before the target has used any
  of it. The limit is 40 ns less than 80 x CLKDIV: with the margin, CLKDIV 2 (5
  MHz) serves a TDO within 70 ns and CLKDIV 4 one within 230 ns. The program
  keeps CLKDIV 1, and the row and the program's header say to use 2 or more with
  a real part.
- **PS/2: no fault, and the shortfalls are on record.** Every corner of the
  timing is read (10 to 16.7 kHz, DAT 5 to 25 us before the falling edge), and
  any CLKDIV up to 750 works. The parity and the stop bit are not checked, and
  after a lost or an extra clock edge the program is out of step until a CLR.
  Each is a test that states what happens today. The chip only listens, so
  sigrok's ps2 decoder checks the test's device and not the chip.
- **Broken versions.** Of 25 of jtag.s, 24 fail and one only starts a tick
  later. Of 28 of ps2_rx.s, 22 fail and 6 are spare ticks outside the bit loop.
- **Cost.** The two new chip tests add 3.74 ms at gate level, an estimated 8
  minutes per push. The Hazard3 bench is one more step of CI's test job, 130 s
  here.
- **Still not checked.** Gate level (the first run is this push), a real JTAG
  part, a keyboard, cables, pads. The simulated TAP and PS/2 device are ours,
  and the PS/2 times are from Adam Chapweske's description, not from IBM's.

## 12-23-2026 (assembler: one number rule; what it took wrong is an error)

- **A delay written in hex was lost without a message.** The check of the spec
  against the tests on the night of 12-22 found that NOP [0xF] assembled to
  6021, a delay of 0, where NOP [15] gives 6f21. The pattern for the delay took
  decimal digits only, and NOP never looked at its operands. No file in
  programs/ writes a delay in hex: all 15 assemble to the same words, config
  values and pins as before.
- **A delay in hex is accepted, not refused.** docs/isa-v0.md says numbers are
  decimal or 0x hex, and I chose to make that true for every number.
  mockingbird/asm.py now reads operands, the delay, .pin, .cfg and .word by one
  rule: decimal digits, or 0x and hex digits.
- **What assembled wrong in silence is now an error with its line number.** An
  operand after NOP, a MOV with both ~ and ::, a .cfg value wider than its
  register, a .pin name defined twice, brackets that are not one number at the
  end of the line, and 0b, 0o, an underscore or a sign in a number. Two forms
  that were errors assemble now: a hex delay after an operand, and a decimal
  number with leading zeros.
- **Proof.** tests/test_asm.py goes from 26 to 94 cases and holds each rule in
  both directions. Against the old assembler 37 of the 68 new cases fail, among
  them 31 of the 32 wrong forms; the 32nd is a label defined twice, which was
  refused already. docs/isa-v1.md gains a section, Assembler checks. The frozen
  docs/isa-v0.md is not edited.
- **Cost.** None on the chip. Nothing under src/ or programs/ changed, and every
  chip suite gives the same simulated time to the nanosecond. pytest goes from
  500 to 568.
- **Left as it is.** A label or a pin name that does not exist is still reported
  as a bad number. A second .cfg line for one register still wins in silence. A
  .pin number is checked against its range only where the pin is used.

## 12-23-2026 (timing claims made true; i2c_pump.s ships with CLKDIV 40)

- **The stress jobs of the night of 12-22 found no fault in the RTL, and lines
  in the docs that said more than was measured.** This entry is the decisions
  that make those lines true. Nothing under src/ changes.
- **Host reply: the limit stays, and a board rule is added.** The chip's limit
  stays SCK high for 4 clocks and low for 4. With no pin delays the reply bit is
  on MISO within 60 ns of SCK falling, so at 4 clocks low a host is left 20 ns
  for both pin delays and its own set-up time. docs/isa-v1.md and docs/info.md
  now ask a host on a board to keep SCK low for 8 clocks or more, which leaves
  100 ns and is what the chip benches use. Only the reply is at stake: commands
  are carried out at either timing. The 60 ns rests on the overnight runs (41 to
  59 ns); the test that holds it is on the branch tests/overnight-holes.
- **programs/i2c_pump.s ships with CLKDIV 40, not 36.** UM10204 counts SCL high
  from the 0.7 VDD point of the rise, and an input that switches lower reads a
  slow SCL high early. With an RC rise in the model and the input at 0.3, 0.5 or
  0.7 VDD, 36 (99.2 kHz) holds every standard-mode time with the 50 ns of 11-25
  only up to a 680 ns rise. 40 (89.3 kHz) holds them up to 1000 ns, the longest
  the mode allows. I chose the claim that holds on any legal bus over the last
  10 kHz: a five-byte read gives 8.2 k bytes per second in place of 9.1 k.
  programs/i2c_master.s already ships with 50, which holds; the 42 the probe
  quotes holds up to 680 ns. tests/test_i2c_rise.py pins each claim from both
  sides.
- **WS2812: the program stays and the page names its datasheet.**
  programs/ws2812.s meets the first WS2812B datasheet with 80 ns or more on
  every time. Against the WS2812B-V5 datasheets a 0 is high 20 ns too long and
  the low after a 1 is up to 180 ns too short. Against the original WS2812's the
  low after a 1 is 50 ns short. Retiming for V5 would be a job of its own.
- **The SPI controllers keep CLKDIV 1 with the limit stated,** as for
  programs/jtag.s on 12-22. At CLKDIV 1 MOSI is set up 20 ns before the sampling
  edge and the device has under 60 ns to answer in modes 0 and 2 (40 ns and
  under 40 ns in modes 1 and 3). CLKDIV 3 in modes 0 and 2, and CLKDIV 2 in
  modes 1 and 3, give every time 50 ns or more.
- **Limits now written down.** At 3.57 MHz the SPI target needs CS a full SCK
  period before the first rising edge. The chip has no spike filter, so
  programs/i2c_target.s does not meet fast mode's tSP: one 20 ns spike on SCL
  broke a two-byte write at 523 of 708 positions. MISO is always driven and the
  host port is mode 0 only. A host that is not in step with the clock holds
  rst_n low for two clocks. Pins are undefined before the first reset clock. A
  link still moves one byte in the clock of its source's CLR. docs/info.md gains
  a table of what each protocol needs on the board.
- **Still not checked.** All of it is the Python model with ideal falls: no real
  bus, part or LED, and the level at which the real pad switches is not known.
  At a START the pump holds data set-up only up to a 500 ns rise. The 60 MHz
  dividers have the same shortfall as 36 and no test. CI runs the pump at 40 on
  the RTL only in the EEPROM bench, which it skips. Three cells of the hardware
  table say not checked.

## 12-23-2026 (tests for the holes the stress jobs found)

- **Three one-line faults in src/ passed every suite.** The 2,129 wrong edits of
  the night of 12-22 showed that no test needed a CLKDIV above 2,047, that make,
  and so gate level, passed when pin 11, 13, 14 or 15 could never be an output,
  and that only the long random run held the rule for two links with one source.
  test/test_reach_chip.py closes the three: CLKDIV with each of its top bits
  set, every pin and output driven alone, links from every source.
- **Promises of the spec that no test held.** The check of the spec against the
  tests counted 24 promises with no test, 11 partly tested and 69 compared with
  the model only. test/test_promises_chip.py (12 tests) and
  test/test_host_timing_chip.py (6) join the default list, and
  test/test_promises_long.py (5, RTL only) has its own line in the workflow.
  Held now: 15 of the 24, all 11, and 33 of the 69. Each docstring names the
  rows of the overnight tables its test holds.
- **The host port's numbers are measured.** The reply bit is on MISO 41 to 59 ns
  after SCK falls at the pin, on the RTL with no pad delay, so the 60 ns behind
  the board rule of this date stands. A short SCK delays the reply and not the
  command, MOSI counts at one clock edge, frames with CS high change nothing,
  and a reset of one clock wins over a command and an instruction. The one
  exception is the PROG word that docs/isa-v1.md names, and it has a test too.
- **reset() in test/test.py waits 8 clocks after rst_n rises, not 5.** It is
  what docs/isa-v1.md asks of a host. No test had counted on the 5.
- **No fault in the RTL.** Every expected value was worked out from the spec
  text and matched at the first run. 100 wrong edits in scratch copies each fail
  the test aimed at them. Of the 35 aimed at the promises, 5 passed the whole
  default list before.
- **Cost.** The default list goes from 61 to 82 tests and from 44.59 to 48.77
  ms, about 9 minutes more at gate level, which skips one test more than before:
  one new test moves the host's pins off the clock grid. The long module is one
  more step of CI's test job, 91 s here.
- **Still not checked.** Gate level: the first run is this push, and the
  short-SCK test is the one to watch there. The reply delay and the long module
  are RTL only, and no delay with pads is known. Of the 24, 8 are in no test on
  this branch: the hex delay, which tests/test_asm.py holds on tools/asm-checks,
  the two of the CLKDIV limit of 12-20, an instruction on the clock of a SHIFT
  or JMPPIN write (2), reset between two clock edges, and two inside the chip
  after a reset.

## 12-23-2026 (1-Wire master program; one program for two speeds)

- **programs/onewire.s makes the chip a 1-Wire bus master.** This is row 15 of
  docs/flexibility-probe.md, judged on paper until now as "expected to fit,
  tight on program memory" at 26 to 30 words. My program has 23 words in one
  page and uses pad 13, open drain, which no other program uses. The host sends
  0 for a reset and pops one byte with two looks at the wire: 0x80 a device,
  0xC0 nobody, 0x00 a wire stuck low. Or it sends a count of 1 to 8 and a data
  byte for that many time slots, and pops one byte with the looks in its top
  bits. ROM commands, the search and the CRC are the host's work. No RTL
  changed.
- **One program for both speeds.** The same words run at standard speed with
  CLKDIV 220 (10.3 kbit/s) and in overdrive with CLKDIV 32 (71.0 kbit/s). The
  host changes speed with the recipe of docs/isa-v1.md: RUN = 0, the new CLKDIV,
  RUN = 1. So every stretch of the waveform is one number of ticks that has to
  fall inside two windows. Overdrive passes every test with CLKDIV 30 to 33.
- **The timing rules.** Eleven times in docs/onewire-brief.md, from the DS2431
  data sheet for both speeds and the DS18B20's 60 us for a written 0, each with
  the 50 ns of 11-25. On top the brief gives the wire a rise of 3 us, 0.5 us in
  overdrive, which is Claude's number and in no data sheet. The simulated device
  goes to all 16 corners of its four windows. The tightest time of my program is
  the look at a read slot in overdrive, 0.60 us after the wire is let go where
  0.55 is needed.
- **Tests.** 23 model tests of the program against a simulated wire and device,
  mockingbird/onewire.py, and 36 tests of the device and its decoder. Three chip
  tests: a session with the change of speed, clock for clock with the model and
  starting with the pad's level left at 1; 1-Wire beside UART on a second
  engine; and sigrok's 1-Wire decoders reading a run back. And a bench of 7
  tests with the slave model of sockit_owm in Verilog (test/sockit_owm/, LGPL 3,
  commit 00d0ea8, unchanged, a test-bench device only), with an early, a middle
  and a late device at each speed. 638 Python, 85 chip and 7 sockit_owm tests
  pass on the branch rebased on main.
- **What catches what.** Of 31 broken versions of Claude's scratch programs the
  model tests catch all, the chip tests 21, sockit_owm's device 16 and sigrok
  12; neither outside check catches one that the model tests miss. Of 29 broken
  versions of my program 17 fail, and the other 12 still meet every row of the
  table: spare ticks, or choices the brief leaves open.
- **Found on the way.** The brief's time for the second look at a reset was one
  rise short and is now 306 us, 31 in overdrive. sigrok's decoder says that
  nobody is there when a presence pulse starts exactly 60 us after the wire is
  high, the last value the data sheets allow, so its test reads a run of its
  own. A program that runs past its last word passes the model tests, because in
  the model an unloaded word is a JMP to the start of its page. On the chip that
  word is what an earlier program left: the brief forbids it and the chip test
  names it.
- **Cost.** The chip bench simulates 55.69 ms instead of 48.77. The two new
  tests that run at gate level take 3.88 ms, an estimated 9 minutes per push.
  The sockit_owm bench is one more step of CI's test job, 227 s here.
- **Still not checked.** Gate level (the first run is this push), a real part on
  the wire, pads. The simulated devices are ours, and sockit_owm's model is a
  link layer fed by our test. The rise of the wire is a dead time and not a
  curve. Parts powered from the wire and a strong pull-up are not supported, and
  a count above 8 is not defined.

## 12-25-2026 (UART at 921600 and 460800 baud; probe row 2 proved)

- **programs/uart_tx_fast.s and programs/uart_rx_fast.s carry UART at 921600 and
  460800 baud.** This is row 2 of docs/flexibility-probe.md, which rested on one
  test that edits the shipped pair as text. The shipped pair spends 8 ticks on a
  bit and misses both rates by 3.1 %. Mine spend 9: with CLKDIV 6 a bit is 54
  clocks, and with CLKDIV 12, set by the host, 108. That is 925,926 and 462,963
  baud, 0.47 % above nominal. 8 and 9 words, with the pins and settings of the
  shipped pair. No RTL changed.
- **The receiver follows a sender from 3.93 % fast to 4.25 % slow of the nominal
  rate.** Measured in the model with frames back to back, at every quarter-clock
  alignment and at both rates: at CLKDIV 6 it is whole from a bit of 52.20 to
  56.66 clocks. docs/uart-fast-brief.md asks for 3 % each way, which is Claude's
  number, so 0.47 of a clock is left on the fast side and 0.73 on the slow side.
  The edges equal the inequalities of my header to 0.01 clock: 10 b >= 87 CLKDIV
  and 9 b <= 85 CLKDIV. The header gives its percentages against the chip's own
  bit, 3.45 % and 4.71 %.
- **Where the spare tick went.** Counted from the tick at which the WAIT saw the
  start bit, data bit k is read at tick 13 + 9k, the stop bit is checked at 85
  and the WAIT runs again at 87. The text edit in tests/test_probe.py reads one
  tick earlier. A receiver like that still meets the 3 %, with 0.07 of a clock
  on the slow side. In mine the fast side is the one to watch: one more
  instruction between the stop check and the WAIT puts it outside the 3 %.
- **Tests.** 31 model tests in tests/test_uart_fast.py, with a bad stop bit, a
  full RX FIFO, a loopback and a table WINDOW that pins the measured edges from
  both sides. Five chip tests in test/test_uart_fast_chip.py: 64 bytes each way
  at once at 921600 with cocotbext-uart on both lines, 91,700 bytes a second
  each way, which needs the host port at its fastest frame of 204 clocks; 20
  each way at 460800; the library's source 2.95 % fast and slow; TX clock for
  clock with the model; sigrok's uart decoder on both lines. 671 Python and 90
  chip tests pass on the branch rebased on main.
- **What catches what.** Of twenty versions of my programs with one change each,
  19 fail a test of the brief. The twentieth, with one tick less before the
  first read, still meets the brief, and only the window test fails it. The chip
  tests alone catch 16.
- **Cost.** tests/test_uart_fast.py takes 57 s. Four of the five chip tests run
  at gate level and take 2.10 ms, an estimated 5 minutes per push. The five add
  2.28 ms to the chip bench, 57.96 ms in all.
- **Still not checked.** Gate level (the first run is this push), a real UART on
  the wires, the demo board, 60 MHz. Every edge in the tests is ideal. Claude's
  scratch runs in the model, which no test holds, show three limits: a low spike
  of 120 ns on an idle line is taken as a start bit and 0xFF is pushed; a sender
  outside the window loses or changes bytes with RX_OVF clear; TX is low from
  reset until the transmitter's first instruction has run. Each bit is read
  once. Both ways at once at 921600 need about 185,000 host frames a second,
  which the demo board's host has not been shown to do.

## 12-27-2026 (the chip is frozen; programs go on)

- **The chip is frozen as of today.** Nothing under src/ has changed since
  c2081f6 of 12-18, and nothing there will change before the submission except
  for a fault found on the board, which goes in with its test.
- **What may still change:** programs with their tests, which Claude writes
  from here on and I read before each push; the documents and the write-up;
  the evidence of the verification work; the Arty wrapper, which I write.

## 12-27-2026 (a program can branch on a data bit; parity in the engine)

- **A program can branch on a data bit with the instruction set as it is.** Gap
  B of docs/flexibility-probe.md said the chip has no operation on a data bit,
  and the header of programs/ps2_rx.s said the engine has no way to compute a
  parity. Both were too strong. JMP PIN branches on a bit that is on a pin. For
  a bit still in OSR, MOV ISR, OSR, then IN NULL, 7, then MOV X, ISR and JMP !X
  branch on the bit that goes out next. No RTL changed.
- **Two programs by Claude show it.** programs/ps2_rx_parity.s, 27 words, is
  the PS/2 receiver with the parity bit and the stop bit checked: a frame that
  fails pushes nothing, and the next one is read as usual. The host is not
  told. programs/uart_tx_parity.s, 23 words, sends 8E1 frames and works out the
  parity bit itself. Both keep the parity in the program counter: the bit loop
  is there twice, one copy for an even count of ones and one for an odd count.
- **Both ways through a bit test take the same time.** A JMP takes one tick
  whether it jumps or not, so every bit of an 8E1 frame is 8 ticks whatever the
  data: 432 clocks at CLKDIV 54, and a frame is 4752.
- **What it costs.** The transmitter executes six instructions a data bit where
  programs/uart_tx.s executes two, and uses X, Y and ISR, so that engine cannot
  receive. The receiver looks at DAT a second time, up to three ticks after the
  falling edge, so its largest CLKDIV is 583 where ps2_rx.s reaches 750.
- **Tests.** 28 model tests in tests/test_ps2_parity.py: all 256 bytes sent
  good, with the wrong parity bit and with a stop bit of 0, every corner of the
  protocol's times with good and wrong frames mixed, the largest CLKDIV pinned
  from both sides. 31 in tests/test_uart_parity.py, which compare every clock
  of the line with the 8E1 frame of each byte, with a decoder of their own in
  mockingbird/uartx.py: all 256 bytes back to back, three rates, a slow host, a
  CLR in a frame. One chip test in test/test_parity_chip.py runs both programs
  on two engines: the line is the model's level for level, sigrok's uart
  decoder reads it with even parity, and sigrok's ps2 decoder prints "Parity
  error" for the frame the chip drops. 732 Python and 91 chip tests pass.
- **What catches what.** A script made every version with one change that it
  could: 123 of the receiver and 107 of the transmitter. The model tests fail
  211. The other 19 still meet the headers: 17 spend a spare tick outside the
  bit loop, one swaps two instructions whose order makes no difference, and one
  runs into an unloaded word, which jumps to the start a tick later. Every
  fifth version also went through the chip test: it caught 42 of the 45 broken
  ones among them.
- **The probe says what is shown.** Row 9 names both receivers, row 18 is new,
  gap B is rewritten, and notes 11, 12 and 13 lose the sentences that rested on
  it. Their verdicts stand: no program here stuffs bits or codes a line, and a
  CRC needs an XOR that the engine does not have.
- **Cost.** The chip test takes 2.67 ms, an estimated 6 minutes per push at
  gate level; the chip bench is 60.63 ms in all. The two model files take 35 s.
- **Still not checked.** Gate level (the first run is this push), a real
  keyboard, a real UART, odd parity (two SETP levels swapped), and a receiver
  for 8E1, which does not exist yet.

## 12-27-2026 (PS/2 to the device, a UART receiver with parity, Manchester)

- **Five more programs by Claude, on the chip as it is.** programs/ps2_tx.s,
  32 words, sends a byte to a PS/2 device. programs/uart_rx_parity.s, 17
  words, receives 8E1 and drops a frame with a wrong parity bit or a stop bit
  of 0. programs/manchester_tx.s, 18 words, and programs/manchester_rx.s, 17
  words, code and decode a Manchester line. programs/link_pulse.s, 8 words,
  sends the 10BASE-T link pulse. No RTL changed.
- **A pad that reads its own level back stands in for an XOR.** The
  Manchester transmitter puts the inverse of the bit on its pad, reads the pad
  with JMP PIN, and makes the second half bit the other level. The PS/2 host
  reads DAT back after each rising edge and inverts X for every 1, which is
  the parity. Both need a bidirectional pad for that line.
- **A wait with a time limit is a loop of two JMPs.** WAIT cannot give up
  (gap D). The Manchester receiver waits for the next edge with one JMP on the
  pin and one that counts X down, and ends the frame when the count runs out.
  The price is that an edge is seen up to two ticks late.
- **Rates and limits, all measured.** Manchester is 16 ticks a bit: 625 kbit/s
  at CLKDIV 5 and 3.125 Mbit/s at CLKDIV 1, where a frame of at most 15 bytes
  goes out of a TX FIFO filled with the engine stopped, because the host port
  is slower than the line. The receiver follows a sender whose half bit is 35
  to 60 clocks where its own is 40. The UART receiver reads a sender 3.2 %
  fast to 3.7 % slow. The PS/2 host works from CLKDIV 44 to 361. Each of these
  is held by tests from both sides.
- **Row 10 of the probe is proved, row 13 keeps its verdict.** 10 Mbit
  Ethernet still does not fit: the Manchester encoder needs 8 ticks for a
  half bit and the frame needs more bytes a second than the host port
  carries. Its link pulse fits. Rows 19 (the UART receiver) and 20
  (Manchester) are new.
- **Shortfalls, stated by tests.** The PS/2 host has no time limit: with no
  device it waits until a CLR. A PS/2 receiver on the same wires counts the
  host's request as a clock edge, so the host has to CLR it after each byte
  it sends. A Manchester frame has to begin with a 1, bits left over at its
  end are dropped, and the host is not told where a frame ended.
- **Tests.** 79 model tests in four new files, with a bench of their own in
  tests/bench.py. On the RTL, test/play.py runs any programs on the chip,
  replays the chip's inputs in the model and compares every pad on every clock;
  test/test_play_chip.py holds its one number from both sides.
  test/test_coding_chip.py runs the five programs that way, and sigrok's uart,
  ps2 and ook decoders read the lines. 816 Python and 94 chip tests pass.
- **What catches what.** 431 versions of the five programs with one change each:
  394 fail a model test. The 37 that pass still meet their header: a spare tick
  where the other side sets the pace or between frames, two instructions in an
  order that makes no difference, one more look for an edge, a PUSH that does
  not block, and a PS/2 count of the zeros in place of the ones, which has the
  same parity in eight bits. Eight tests were added where a version showed a
  hole.
- **Cost.** The two chip modules take 1.76 ms, an estimated 4 minutes per push
  at gate level; the chip bench is 62.39 ms in all. The four model files take
  about 100 s.
- **Still not checked.** Gate level (the first run is this push). A real
  keyboard, UART or Manchester receiver. A link partner for the pulse, which
  needs a line driver and a transformer. The PS/2 device of the chip test
  clocks three times faster than the protocol allows, to keep that run short,
  and of the 16 ms between two link pulses the chip test runs 0.7 ms.

## 12-27-2026 (CAN: a transmitter and a listener)

- **Two more programs by Claude, on the chip as it is.** programs/can_tx.s, 64
  words, sends CAN frames: it waits for a free bus, sends the start bit, stuffs,
  loses an arbitration within the bit and reads the ACK slot. programs/can_rx.s,
  26 words, gives the host every bit of every frame on the bus. No RTL changed.
- **The CRC stays with the host, so this is not a full node.** The engine has no
  XOR. The host pushes the bits of a frame with the CRC in them, and for the
  listener it takes the stuff bits out and checks the CRC; mockingbird/can.py
  does both. Nothing on the chip acknowledges a frame or sends an error frame,
  so two of these chips alone cannot talk. Row 11 of the probe now says "fits in
  part".
- **Stuffing is a count and a look at the bus.** Y holds how many equal bits may
  still follow. JMP PIN reads the level of the last bit from the bus, the bit
  test of row 18 reads the next bit from OSR, and at 0 the program sends the
  other level without shifting OSR. The same look at the bus, in a recessive
  bit, is the arbitration.
- **Both pages are full.** A JMP stays in its page, so the bit loop is the 32
  words of page 1 and page 0 holds the head and the two ends of a frame, with
  seven words of padding because the assembler cannot place code. The loop
  leaves through word 63 into word 0, which tells a finished frame from a lost
  one by X.
- **The transmitter never holds the bus.** Its first version blocked in a PULL
  when the host's bytes ran out inside a frame, with the pad dominant if that
  was the level. Now that PULL is NOBLOCK and loads from X the 0x00 that ends a
  frame: the program ends the frame there and lets the bus go. A 0x00 alone is
  skipped, so a late end of frame starts nothing. The price: bytes that come
  late go out as a frame of their own.
- **The listener's window was first measured too wide.** With frames from a seed
  it read senders 3 % either way. With frames built to go ten bits without a
  sync edge, the longest a frame can, it is 2 %: 49 to 51 clocks a bit at CLKDIV
  2, 98 to 102 at 4, 195 to 204 at 8. The header and the probe say 2 %, and
  those frames are in the test.
- **Tests.** 43 model tests in tests/test_can.py, on a bus with nodes of its own
  that check stuffing, form and CRC and acknowledge only a right frame. The CRC
  function is held to the check value of CRC-15/CAN, 0x059E; once, while it was
  written, it was also compared with the crccheck library on 200 random strings.
  test/test_can_chip.py runs two transmitters, the listener and a node on one
  bus on the RTL, every pad against the model on every clock, and sigrok's can
  decoder reads the three frames; that decoder does not check the CRC. 861
  Python and 95 chip tests pass.
- **What catches what.** Claude's script made 387 versions of the two programs
  with one change each, and the model tests catch 343. The 44 others were read
  one by one. 30 add or drop a tick where no bit is on the bus; 5 swap two
  instructions whose order makes no difference; 2 run through the padding to the
  same place; 2 take out a MOV ISR, NULL that guards and changes nothing; 2 make
  a PUSH or a PULL block or not; 2 move the listener's sample point by a tick,
  and the measured window is the same; one turns a configuration bit that the
  program does not use. Eight more passed at first and showed four holes, and
  each hole has a test now: the listener's wait for a free bus, its PUSH after a
  frame when the FIFO is full, the clock at which the transmitter reads the ACK
  slot, and how long it holds a dominant bit when the bytes run out.
- **Cost.** The chip test takes 1.13 ms, an estimated 2.5 minutes per push at
  gate level; the chip bench is 63.52 ms in all. The model file takes about 37
  s.
- **Still not checked.** Gate level (the first run is this push). A transceiver,
  a real bus, or a CAN controller as the other node: the nodes here are Claude's
  own. Error frames from other nodes. Frames with a 29-bit identifier go through
  the transmitter as other bits and none is tested; one remote frame is.

## 12-27-2026 (Low-speed USB: a transmitter of packets and a listener)

- **Two more programs by Claude, on the chip as it is.** programs/usb_tx.s, 64
  words, sends low-speed USB packets on two pads: NRZI coding, bit stuffing and
  the end of packet are done in the engine. programs/usb_rx.s, 32 words, gives
  the host the level of D+ in every bit time of every packet and marks where
  each ends. No RTL changed.
- **It is packets on the wire, not a device or a host.** The CRCs stay with the
  host, because the engine has no XOR. And an answer is due 7.5 bit times after
  a packet, 248 clocks, where the host port needs 196 clocks for one byte, so
  nothing here can read a packet and answer it. Row 12 of the probe now says
  "fits in part" and says both.
- **Both lines move in one clock.** Two SETPs would move D+ and D- a tick apart.
  An OUT of two bits moves both pads at once, but OUT takes its bits from OSR,
  where the packet is. So the packet waits in ISR while OSR holds the two
  levels, and a bit is taken from OSR by a turn through ISR. The loop is the 32
  words of page 1 and uses all four registers; JMP PIN reads D+ back from its
  pad to know which way to swap.
- **The listener reads both lines but pushes one.** Pushing both would be a byte
  every 132 clocks, more than the port pops. It reads D+ and D- together only to
  see both low, the end of a packet, and pushes D+ alone. D+ does not show which
  of the last levels were still bits; a packet is whole bytes, and usb.parse()
  finds the end by that. A first draft that waited for eight equal levels
  instead was dropped before any test: it could not have split packets two bit
  times apart.
- **33 ticks a bit.** That is 1.515 Mbit/s, 1.0 % fast, inside the 1.5 % a low-
  speed sender is allowed. Measured with packets that hold the lines for seven
  bit times, at every alignment: the listener reads a sender whose bit is 32.0
  to 34.5 clocks, where the standard's is 33.3 and its two ends are 32.8 and
  33.8.
- **Tests.** 36 model tests in tests/test_usb.py. The CRC functions are held to
  packets that every bus trace shows and to the examples of the USB-IF's paper
  on its CRCs, written from memory. sigrok's usb_signalling and usb_packet
  decoders read a SETUP stage from the model's lines and a status stage from the
  chip's; usb_packet computes both CRCs itself and reports no error.
  test/test_usb_chip.py runs both programs on two pads on the RTL with an answer
  from another sender, every pad against the model on every clock; for it,
  play() in test/play.py got a gap between engine starts. 899 Python and 96 chip
  tests pass.
- **What catches what.** Claude's script made 393 versions of the two programs
  with one change each, and the model tests catch 364. The 29 others were read
  one by one. 15 add a tick where no bit is on the lines, 9 of them in words
  that are never executed; 7 swap two instructions whose order makes no
  difference; 2 take out a MOV OSR, NULL that guards and changes nothing; 3
  change the first count of 1s, which the SYNC's first 0 sets again; one moves
  the listener's first sample by a tick; one turns a configuration bit that the
  program does not use. Fifteen more passed at first and showed three holes, and
  each hole has a test now: an OUT that also wrote a third pad or its direction,
  the listener's wait for idle lines, and its PUSH at the end of a packet when
  the FIFO is full.
- **Cost.** The chip test takes 0.67 ms, an estimated 1.5 minutes per push at
  gate level; the chip bench is 64.20 ms in all. The model file takes about 7 s.
- **Still not checked.** Gate level (the first run is this push). Anything
  electrical: the pads' edges are faster than a low-speed driver's, and no USB
  device, host, hub or transceiver has been on the pins. The other sender in the
  tests is Claude's own. A host that does more than push bytes: none of the
  frames, keep-alives or resets of a real bus is here.

## 12-27-2026 (Framed UART: DMX512, Modbus RTU, LIN, and MIDI)

- **One more program by Claude, for three buses.** programs/uart_tx_frames.s, 25
  words, is a UART transmitter with two stop bits, a break of any length and a
  driver-enable pin. At CLKDIV 25 it sends DMX512 frames, at 54 or 651 Modbus
  RTU frames on RS-485, at 326 the frames of a LIN master. No RTL changed.
- **One program, three rows.** DMX512, Modbus RTU and LIN differ in the rate, in
  the break and in what the bytes mean, and all three are in what the host
  pushes. Rows 21 to 23 of the probe each say that the words are the same 25,
  and each has its own tests and its own sigrok decoder.
- **MIDI needed no program.** It is 8N1 at 31250 baud, and the shipped uart_tx.s
  and uart_rx.s count 8 ticks a bit, so CLKDIV 200 is that rate exactly. Row 24
  says so, and tests/test_midi.py shows it in the model.
- **What stays with the host.** The CRC of Modbus, the checksum of LIN and the
  parity bits of its identifier: the engine has no XOR. mockingbird/framed.py
  has all three. The host also keeps the silence between two Modbus frames, and
  has to keep ahead inside one, which the port does from CLKDIV 3 up.
- **Sending side only.** uart_rx.s takes bytes but does not see a break, so
  nothing here receives DMX512 or a LIN header. A Modbus answer or a LIN slave's
  answer could be read by uart_rx.s on a second engine; that was not tried.
- **Two stop bits and sigrok's dmx512 decoder.** With exactly two stop bits that
  decoder takes its last sample of a slot on the edge of the next start bit and
  loses its place. The sigrok tests push every slot with a count of its own,
  which puts 5.5 us of mark between slots, as DMX512 allows; frames with slots
  back to back are read by the tests' own reader.
- **Tests.** 25 model tests in tests/test_uart_tx_frames.py and 6 in
  tests/test_midi.py. sigrok's dmx512, modbus, lin and midi decoders read the
  frames; modbus and lin compute the CRC and the checksum themselves, and each
  is shown a wrong one. test/test_uart_tx_frames_chip.py sends a DMX512 frame
  and a LIN frame on the RTL, every pad against the model on every clock. 931
  Python and 97 chip tests pass.
- **What catches what.** Claude's script made 117 versions of the program with
  one change each, and the model tests catch 115. The 2 others were read: one
  adds a tick before the first count is taken, with the line already high and
  the driver off; one turns a configuration bit that the program does not use.
  Eight more passed at first and showed three holes, and each hole has a test
  now: a last jump that could go missing because an unloaded word jumps to the
  same place, the order and the ticks in which the two pins are set at the
  start, and the time the driver is off between two frames.
- **Cost.** The chip test takes 0.76 ms, an estimated 1.7 minutes per push at
  gate level; the chip bench is 64.95 ms in all. The two model files take about
  5 s.
- **Still not checked.** Gate level (the first run is this push). Modbus and
  MIDI on the chip: the Modbus tests are in the model, with the words that the
  chip test runs; MIDI is model only. Anything electrical: no RS-485 or LIN
  transceiver, no opto-isolator, no fixture, device or instrument has been on
  the pins. RDM was not tried.

## 12-27-2026 (I2S and NEC infrared transmitters)

- **Two more programs by Claude, each in one page.** programs/i2s_tx.s, 32
  words, sends 16-bit stereo sound to a DAC in the Philips I2S format.
  programs/ir_nec_tx.s, 31 words, sends NEC remote control frames to an infrared
  LED and makes the 38 kHz carrier itself. Rows 25 and 26 of the probe are new.
  No RTL changed.
- **I2S at 48.83 kHz, not 48.** A bit is 16 ticks and CLKDIV 2 makes it 32
  clocks, where 48 kHz would need 32.55. A DAC follows the clock it is given, so
  the sound is 1.7 % fast. 44.1 kHz is not reached. At CLKDIV 2 a byte lasts 256
  clocks, more than the 196 the host port needs, so the host keeps ahead.
- **WS one bit early cost a second copy of one bit.** The format changes WS at
  the start of the last bit of the word before, and a loop learns that it is
  over only inside its last bit. So the low byte's loop ends one bit early, and
  the last bit is written out twice, once with WS going high and once with WS
  going low; Y remembers which word it is. A bit is 16 ticks so that the test of
  Y and the PULL fit into half a bit.
- **The start is a bit with WS high and a bit in which it falls.** An earlier
  program can leave the pins at any level, and a receiver frames words by seeing
  WS change between two rising edges of SCK. One more word of program, the 32nd,
  makes the first word framed like every other.
- **The infrared bit goes through a pad.** X counts carrier cycles, Y the bits
  of a byte and ISR the bits still to send, so the bit test of row 18, which
  needs X and ISR, has no room. The bit is put on a second pad and JMP PIN reads
  it back. That pad is lost to anything else. The other way was a second page of
  program.
- **The pause after the leader is the host's byte.** That byte is what tells a
  frame, 127, from a repeat code, 63, and it costs one word, where a test in the
  program would have taken about four. The number of bits is the host's too, so
  a 16-bit address is the same program.
- **Two ticks the program could not hide.** The first bit of every byte is 2
  ticks, 9 us, longer, for the PULL and the reload of Y: 0.8 % of a 0. Making it
  even would take two more words, and the page has one left.
- **Tests.** 16 model tests in tests/test_i2s.py and 26 in tests/test_ir_nec.py.
  sigrok's i2s decoder reads the words, and its ir_nec decoder a frame and a
  repeat code at the protocol's own rate, 4.3 million clocks in the model.
  test/test_i2s_chip.py and test/test_ir_nec_chip.py run on the RTL, every pad
  against the model on every clock; the infrared one runs a frame and a repeat
  code on two engines at once, at CLKDIV 2, since the protocol's rate would be
  two and a half hours at gate level. 973 Python and 99 chip tests pass.
- **What catches what.** Claude's script made 305 versions of the two programs
  with one change each, and the model tests catch 299. The 6 others were read: 5
  swap two neighbouring instructions whose order makes no difference, such as a
  PULL and the reload of a count; one adds a tick before the infrared program
  takes its first byte, with the LED off. No version showed a hole in the tests
  this time.
- **Cost.** The two chip tests take 0.32 and 1.00 ms, an estimated 3 minutes per
  push at gate level; the chip bench is 66.28 ms in all. The two model files
  take about 10 s.
- **Still not checked.** Gate level (the first run is this push). Anything
  electrical: no DAC, LED, transistor or receiver module has been on the pins.
  I2S with other word lengths or a master clock. Other infrared protocols.
  Receiving, for both.

## 12-27-2026 (DHT22 reader, pulse width meter, SPI devices)

- **Two more programs by Claude, and four devices with no new program.**
  programs/dht22.s, 19 words, reads an AM2302 (DHT22) humidity and temperature
  sensor. programs/pulse_width.s, 17 words, triggers an ultrasonic ranger such
  as the HC-SR04 and measures the pulse it answers with. A MAX7219, a 74HC595, a
  WS2801 string and an APA102 string run on programs/spi_master.s as it shipped.
  Rows 27 to 29 of the probe are new. No RTL changed.
- **The bit is the level 45 to 50 us after the rise.** A 0 is high for 26 us and
  a 1 for 70, so one look in between tells them apart: a WAIT with a delay, then
  IN. Every measured window is wider than the data sheet's range; the closest is
  the high of a 0, read from 16 to 44 us where the data sheet has 22 to 30.
- **The reader's PUSH does not wait.** The sensor does not wait either. With a
  PUSH that waits, a host that had left 16 bytes in the FIFO parked the program
  in the middle of a reading until a CLR. Now the byte is dropped, RX_OVF tells
  the host, and the next reading starts right.
- **The checksum is the host's.** The engine cannot add. The five bytes go up as
  they came.
- **The meter counts looks, in X and Y.** No register holds 16 bits, so X counts
  256 looks and Y the times X ran out. The 256th look takes 2 ticks more, and
  mockingbird/pulse.py allows for it. A width is right to within 1 tick below
  and 2 above: 2 us at CLKDIV 50, a third of a millimetre for the ranger. The
  meter's PUSH waits, since nothing is timed after the pulse.
- **No time limit in either.** Both wait with WAIT, so a missing sensor parks
  them until the host clears the engine. A counting loop in place of each WAIT,
  as in row 20's receiver, was not tried. Both headers and gap D say so.
- **SPI devices are tests only.** CS low around a count of bytes is already the
  MAX7219's load signal and the 74HC595's latch clock. What is awkward is in
  note 29: the host has to pop a byte for every byte sent, from devices that
  send none.
- **Tests.** 17 model tests in tests/test_dht22.py, 12 in
  tests/test_pulse_width.py and 6 in tests/test_spi_devices.py. sigrok's am230x
  decoder reads the reader's wire and checks the checksum; its max7219 and
  rgb_led_spi decoders name the registers and the colours.
  test/test_sensors_chip.py runs both programs on two engines on the RTL, every
  pad against the model on every clock, with a sensor 25 times as fast, since a
  reading at its own rate would be about 13 minutes at gate level. 1010 Python
  and 100 chip tests pass.
- **What catches what.** Claude's script made 164 versions of the two programs
  with one change each, and the model tests catch 146. The 18 others were read:
  16 add a tick where nothing is timed and 2 swap two instructions whose order
  makes no difference. Three more passed at first. Two of them, a PUSH of the
  meter that does not wait, showed a missing test, a host that pops late, which
  is there now. The third, the same change in the reader, showed that the
  changed program was the better one, and the reader now has that PUSH.
- **Cost.** The chip test takes 0.51 ms, an estimated 1.2 minutes per push at
  gate level; the chip bench is 66.79 ms in all. The three model files take
  about 28 s.
- **Still not checked.** Gate level (the first run is this push). Anything
  electrical: no sensor, ranger, display, shift register or LED string has been
  on the pins. The sensor and the ranger are models that Claude wrote; the
  74HC595 and the APA102 are a few lines in the test. The DHT11. A pulse longer
  than 131 ms.

## 12-27-2026 (PWM, servo and stepper programs)

- **Three more programs by Claude, none of them a bus.** programs/pwm.s, 13
  words: PWM with 256 levels. programs/servo.s, 18 words: the pulses of a hobby
  servo. programs/stepper.s, 15 words: step and direction for a stepper motor
  driver. Each makes a waveform from a byte and keeps making it. Rows 30 to 32
  of the probe are new. No RTL changed.
- **PULL NOBLOCK keeps the last value.** On an empty FIFO it loads OSR from X.
  The counting loops use X up, so ISR holds the value and hands it back to X
  just before the PULL. That is three words, and the host pushes a byte only
  when something changes.
- **PWM: a constant period and two clean ends.** Two loops, one for the high
  part and one for the low, make the period 267 ticks whatever the level. Level
  0 jumps over the high part and 255 over the low part, so neither end has a
  sliver of the other. The cost is in between: the pin is high for the level
  plus 3 ticks, so the first step is 1.5 % and the last 3.7 %, where every other
  step is 0.37 %.
- **Servo: 8 us a step, and a period that is not constant.** The pulse is 500 us
  and 8 us for every step of the position, with a tick of 4 us. The low time is
  fixed, so the period is 19 to 21 ms. A servo reads the pulse, not the period.
  A constant period was not tried.
- **Stepper: a run carries its own speed.** Two bytes: direction and up to 127
  steps, then the speed. A motor needs a ramp, and CLKDIV is not to be changed
  on a running engine, so the speed is a count in the program and the host sends
  a row of short runs. The number of steps is doubled by the OUT that takes the
  direction bit away, which is what counting the edges of STEP needs.
- **The servo's first version lost a position.** With two bytes waiting at the
  start the first was never used: the PULL NOBLOCK took the second straight
  after the first PULL. Claude's own test showed it. The start now jumps past
  the second PULL.
- **Tests.** 13 model tests in tests/test_pwm.py, 22 in tests/test_servo.py and
  21 in tests/test_stepper.py. sigrok's pwm decoder measures the duty cycle and
  the period of the PWM and of the servo pulses at their own rates, and its
  stepper_motor decoder the speed and the position. test/test_motion_chip.py
  runs the three programs on three engines at once on the RTL, every pad against
  the model on every clock. 1069 Python and 101 chip tests pass.
- **What catches what.** Claude's script made 209 versions of the three programs
  with one change each, and the model tests catch 201. The 8 others were read: 5
  add a tick before the first byte is taken and 3 swap two instructions whose
  order makes no difference. No version showed a hole in the tests this time.
- **Cost.** The chip test takes 0.59 ms, an estimated 1.3 minutes per push at
  gate level; the chip bench is 67.38 ms in all. The three model files take
  about 10 s.
- **Still not checked.** Gate level (the first run is this push). Anything
  electrical: no LED, driver, servo or motor has been on the pins. Whether a
  motor follows a ramp made of runs. A bridge with two inputs and dead time.

## 12-27-2026 (Wiegand both sides, DALI forward frames)

- **Three more programs by Claude.** programs/wiegand_tx.s, 25 words, is a card
  reader's side of the two Wiegand lines, and programs/wiegand_rx.s, 9 words,
  the door controller's side. programs/dali_tx.s, 23 words, sends the forward
  frames of the DALI lighting bus. Rows 33 and 34 of the probe are new. No RTL
  changed.
- **The Wiegand bit picks its line through the pad.** OUT puts the bit on D0,
  which is already the pulse of a 0. JMP PIN reads D0 back, and a 1 gets its
  pulse on D1. No register is spent on the bit test, and X and Y stay free for
  the two counts, bits in the frame and bits in the byte. The price: the pulse
  of a 1 begins 75 us later in its bit than the pulse of a 0, which a controller
  does not see.
- **The receiver watches two pins without WAIT.** WAIT takes one pin. One IN
  reads both lines behind six 1s, the inverse is 0 while both are high, and JMP
  !X goes round: four instructions, a look every 8 us, where the shortest pulse
  a reader sends is 20.
- **A byte for every bit.** What the look leaves in X is 1 for D0, 2 for D1 and
  3 for both lines low, a fault, and the program pushes it as it is. Packing the
  bits would need the program to know where a frame ends, and a card's 26 bits
  end in the middle of a byte. The host has the clock for that.
- **The receiver's PUSH does not wait,** as in the DHT22 reader: a full FIFO
  drops the byte and sets RX_OVF, and the program goes on looking.
- **DALI is row 20's coding with a frame around it.** The start bit, two bytes
  in place of a count from the host, and the idle time. Nothing reads a backward
  frame, so this side can command and cannot ask. A receiver would be a second
  program on a second engine and was not written.
- **The idle time is 264 ticks, 13.75 ms.** Claude's first version idled for 211
  ticks, 10.99 ms, which meets the standard's first edition: two stop bits and
  9.17 ms between forward frames. DALI-2, the second edition, asks for 13.5 to
  14.7 ms from a frame's last rising edge to the next start bit, so the count
  went up before the patches went out: 13.75 ms after a last bit of 0 and 14.17
  ms after a 1. A test measures both on the line.
- **Tests.** 21 model tests in tests/test_wiegand_tx.py, 11 in
  tests/test_wiegand_rx.py and 25 in tests/test_dali.py. sigrok's wiegand
  decoder reads a card at the transmitter's own rate, and its dali decoder names
  the address and command of six frames. test/test_wiegand_dali_chip.py runs all
  three on the RTL, Wiegand from one engine into another, every pad against the
  model on every clock. 1129 Python and 102 chip tests pass.
- **What catches what.** Claude's script made 266 versions of the three programs
  with one change each, and the model tests catch 253. The 13 others were read:
  7 add a tick where nothing is timed and 6 swap two neighbouring instructions
  whose order makes no difference. No version showed a hole in the tests this
  time.
- **Cost.** The chip test takes 0.54 ms, an estimated 1.2 minutes per push at
  gate level; the chip bench is 67.92 ms in all. The three model files take
  about 19 s.
- **Still not checked.** Gate level (the first run is this push). Anything
  electrical: no reader, controller, DALI interface or control gear has been on
  the pins. A filter against spikes on the Wiegand lines. DALI backward frames.

## 12-27-2026 (NEC infrared receiver, quadrature decoder)

- **Two more programs by Claude, both receiving.** programs/ir_nec_rx.s, 32
  words, reads the frames of an NEC remote control behind a receiver module: the
  other side of row 26. programs/quadrature.s, 22 words, keeps the position of
  an incremental encoder. Rows 35 and 36 of the probe are new. No RTL changed.
- **The receiver takes its time from an edge at every bit.** A bit is told by
  when the next burst comes. Claude's first version counted on from the last
  edge after a 0 and failed with a remote control 10 % off. The second took an
  edge at every bit and read 90 to 110 %, because at a byte boundary its look at
  the line and its choice of path were four ticks apart. The third counts the
  bits before the look, so the IN and the JMP PIN that follows it see the same
  line: 84 to 119 %, measured, with the bursts as sent.
- **Always four bytes for the host.** A frame is its four bytes. A repeat code
  is 0, 0, 0 and what was left of the count of the pause, 1 to 47. A frame that
  breaks off is filled with 0 when the next leader comes. So the host pops in
  fours and never loses its place. The PUSH waits: a full FIFO costs frames and
  not the count.
- **What the receiver cannot do.** WAIT has no time limit (gap D) and both
  registers are counts, so the rest of a broken frame is only pushed when the
  next burst comes, and the bit of its last burst reads as 1. The inverted bytes
  are the host's to check. There is no filter: 2 ms of anything low is a leader.
- **The decoder counts up with a counter that only counts down.** JMP X-- is the
  engine's one way to count. A step up is the inverse, a step down and the
  inverse again; each end of the byte has a word that carries on at the other.
  Only the edges of A are counted, two for a period, with B as the JMP pin.
- **A position and not a step.** The byte after every edge is the position, and
  the PUSH does not wait. A host that falls behind loses bytes, with RX_OVF set,
  and is right again with the next one it pops.
- **Three words that could never run.** Claude's first version had a word for
  each end of the byte on all four paths, 25 words. Its broken versions passed
  every test where two of those words were changed: the program waits for A high
  and A low in turn, so the position is even whenever A is low, and 255 + 1 can
  only come at a fall of A and 0 - 1 at a rise. The words went out, and a test
  holds the reason over 4000 quarters with and without bounce.
- **Tests.** 61 model tests in tests/test_ir_nec_rx.py and 28 in
  tests/test_quadrature.py. sigrok's ir_nec decoder reads the line that the
  receiver reads, and its rotary encoder decoder counts the lines that the
  decoder counts. test/test_ir_nec_rx_chip.py runs row 26's transmitter on one
  engine into the receiver on another, with the bench as the receiver module,
  and the decoder on a third; every pad against the model on every clock. 1220
  Python and 103 chip tests pass.
- **What catches what.** Claude's script made every version of the two programs
  with one change and ran each through the model tests, twice. The first pass
  showed four holes in the receiver's tests (how long a leader is, a long burst
  inside a frame, a full FIFO at a repeat code, the two limits one tick apart)
  and the three words of the decoder; eight tests were added. The second showed
  three more in the receiver's (a full FIFO at a frame and at a frame that broke
  off, how long a leader is after one); four tests were added. Now 248 versions
  are made and 225 are caught. The 23 others were read: 18 add a tick where
  nothing near is timed or on a path that is not the longest, 4 take another way
  to the same place, and 1 swaps two instructions whose order makes no
  difference.
- **Cost.** The chip test takes 1.35 ms, an estimated 3 minutes per push at gate
  level; the chip bench is 69.27 ms in all. The two model files take about 22 s.
- **Still not checked.** Gate level (the first run is this push). Anything
  electrical: no receiver module, remote control or encoder has been on the
  pins. Other infrared protocols. The edges of B, an index input, a filter.

## 12-27-2026 (DMX512 receiver, Microwire, PDM microphone, HX711)

- **Four more programs by Claude, each for a part on the pins.**
  programs/dmx512_rx.s, 15 words, reads DMX512 frames: the other side of row 21.
  programs/microwire.s, 18 words, reads and writes the 93C46 family of serial
  EEPROMs. programs/pdm_rx.s, 11 words, clocks a PDM microphone and packs its
  bits. programs/hx711.s, 17 words, reads the converter of load cells. Rows 37
  to 40 of the probe are new. No RTL changed.
- **The DMX512 receiver marks a frame's end with a byte that it takes.** Only
  the break says where a frame begins, and a byte for the host cannot carry it.
  Claude's first version stopped at a PULL when the next break came, for the
  host to see it stalled. The status byte says stalled at a WAIT too, so a
  receiver between two slots looked the same. Now the host pushes two bytes for
  a frame and the program takes the second at the next break: the TX FIFO empty
  is the mark. Gap K of the probe is new.
- **A break is 40 us of low.** The longest low inside a slot is 36 us, and the
  shortest break 88. The program looks every two ticks. A frame is over when a
  first stop bit is low, 37.5 us into the next break, so a host as fast as its
  port gets every frame with the shortest breaks; a slower one gets every other
  frame, whole. The PUSH does not wait: the sender owns the timing.
- **Microwire is the SPI master with a count of bits.** Claude's first version
  was spi_master.s with CS the other way round, whole bytes, and 0s before the
  start bit. sigrok's microwire decoder read every such frame as a status check:
  it wants the start bit on the first rising edge of SK. The program now takes
  the number of bits, so a frame is the instruction and nothing else.
- **DO is read two ticks after the rising edge, at CLKDIV 15.** Claude first
  reckoned the time the part has at CLKDIV 10 without the three clocks of the
  pads; it is 340 ns, and the slowest parts of the family take 400. At CLKDIV 15
  it is 540 ns, and every time on the pads is inside the 1.8 V column of
  Microchip's table. CLKDIV 10 is for parts on 2.5 V and more.
- **The PDM reader's clock is the program.** Four ticks low, four high, the bit
  read one tick before the rise; CLKDIV 6 is 1.0417 MHz and 130 kB a second. The
  PUSH does not wait, since the clock must not stop. Claude's header first said
  that no faster clock fits the host port. A test showed that CLKDIV 5 and 4 do
  and 3 does not, and the header says that now. The filter that makes samples is
  the host's.
- **The HX711 reader never leaves SCK high.** SCK high for 60 us powers the part
  down. The program waits for the host only at its PUSH, with SCK low, and its
  first word puts SCK low, since a CLR leaves pads as they are. The gain is a
  byte that the host may push or not: PULL NOBLOCK with X loaded from OSR first
  keeps the old one.
- **Tests.** 34 model tests in tests/test_dmx512_rx.py, 21 in
  tests/test_microwire.py, 19 in tests/test_pdm_rx.py and 17 in
  tests/test_hx711.py. Each program runs against a simulated part in
  mockingbird/. sigrok's dmx512 decoder reads the line that the receiver reads,
  and its microwire and 93xx EEPROM decoders name the instructions.
  test/test_readers_chip.py has two tests: row 21's transmitter on one engine
  into the receiver on another, with the microphone reader and the HX711 reader
  on two more; and a write and a read of a 93C46. Every pad against the model on
  every clock. 1315 Python and 105 chip tests pass.
- **What catches what.** Claude's script made every version of the four programs
  with one change and ran each through the model tests: 291 versions. Three that
  passed showed holes: the receiver's second PULL could have been one that does
  not wait, the Microwire program could have left SK as it was at its start, and
  its last PUSH of a frame could have been one that does not wait. A test was
  added for each. Now 273 are caught. The 18 others were read: 14 add a tick
  where nothing near is timed, and 4 swap two instructions whose order makes no
  difference.
- **Cost.** The two chip tests take 1.08 ms, an estimated 2.5 minutes per push
  at gate level; the chip bench is 70.34 ms in all. The four model files take
  about 26 s.
- **Still not checked.** Gate level (the first run is this push). Anything
  electrical: no transceiver, EEPROM, microphone or HX711 has been on the pins.
  RDM. The Microwire instructions that write and erase the whole part. Two
  microphones on one line. Powering the HX711 down on purpose.

## 12-27-2026 (gamepads, infrared in units, HDMI CEC, printer port)

- **Four more programs by Claude.** programs/gamepad.s, 16 words, reads NES and
  SNES pads and chains of shift registers. programs/ir_pattern_tx.s, 20 words,
  sends infrared frames made of units: RC-5, and RC-6 and Sony's SIRC with two
  numbers changed. programs/cec_tx.s, 31 words, is an initiator for HDMI CEC.
  programs/centronics.s, 9 words, is a printer port. Rows 41 to 44 of the probe
  are new. No RTL changed.
- **The gamepad reader takes its pace from the host.** One byte, the number of
  bits less one, starts a reading, so the same words read 8 bits of an NES pad,
  16 of an SNES pad, or 256 of a chain. The program waits for the host only with
  CLK high and LATCH low, where the register keeps its place.
- **The infrared transmitter does not know bits.** The host pushes a pattern of
  units, bursts and pauses. Row 26 needed a second pad to branch on the bit it
  sends. Here the carrier runs on the pad's level all the time and the unit's
  bit goes to the pad's enable with OUT DIR, so there is no branch. The price is
  a bidirectional pad and a pull-down at the LED's driver. A unit has 31 pulses
  where RC-5 has 32, and the carrier is 1.1 % under 36 kHz.
- **A CEC message that is not taken stops the program.** Claude's first version
  sent every block whatever the acknowledge bits were; sigrok's decoder, like a
  follower, did not take what came after a block that was not acknowledged. Its
  second went on to the next message 17 ms later, too soon for a host on a
  serial line to clear what was left. Now a control byte with every block names
  the acknowledge bit that lets the message go on, and after any other the
  program stops until the host clears the engine. The EOM bit comes from the
  same control byte.
- **The CEC program does not listen while it sends.** It waits for a free line,
  18.3 ms, and reads the acknowledge bits. An initiator that starts in the same
  instant is not seen, and nothing on the chip is a follower. Row 43 says fits
  in part.
- **The printer port puts a byte on eight pads in one clock.** OUT PIN with a
  count of 8 on the bidirectional pads; STROBE two ticks later; JMP PIN on BUSY
  before the next byte. It takes all eight pads. ACK is not read: BUSY alone
  holds a byte back, if it rises within 5.94 us.
- **Tests.** 45 model tests in tests/test_gamepad.py, 33 in
  tests/test_ir_pattern_tx.py, 29 in tests/test_cec_tx.py and 22 in
  tests/test_centronics.py. Each program runs against a simulated part in
  mockingbird/. sigrok's decoders name the gamepad's buttons, the RC-5 and RC-6
  frames and the CEC messages, and read the printer's bytes.
  test/test_ports_chip.py has two tests: the gamepad reader, an RC-5 frame and
  two CEC messages on three engines, and 15 bytes to a printer. Every pad
  against the model on every clock. 1448 Python and 107 chip tests pass.
- **What catches what.** Claude's script made every version of the four programs
  with one change and ran each through the model tests: 365 versions. Four that
  passed showed holes: the gamepad reader's PUSH at the end of a reading could
  have been one that does not wait, and the CEC program could have left the
  pad's level as it was, read two pins for one, and fetched the next control
  byte without waiting. A test was added for each. The test of the pad's level
  showed more: started after a program that drove the pad, the CEC program
  pulled the line low for a tick. Its first two instructions were swapped, and
  it now lets the pad go first. Now 347 are caught. The 18 others were read: 10
  add a tick where nothing near is timed, 5 swap two instructions whose order
  makes no difference, 2 change the instruction that only fills the start bit's
  time, and 1 moves a pin name that no instruction uses.
- **Cost.** The two chip tests take 1.02 ms, an estimated 2.3 minutes per push
  at gate level; the chip bench is 71.36 ms in all. The four model files take
  about 25 s.
- **Still not checked.** Gate level (the first run is this push). Anything
  electrical: no pad, LED, TV or printer has been on the pins. Receiving RC-5,
  RC-6 or SIRC. A CEC follower, and two initiators at once. The printer's ACK
  and status lines, and the other modes of IEEE 1284.

## 12-27-2026 (SPI flash and AVR, I2S microphone, input capture, HD44780)

- **Three more programs by Claude, and two parts on a program that was there.**
  programs/i2s_rx.s, 28 words, reads an I2S microphone. programs/capture.s, 15
  words, times the low and high phases of a line, for SENT sensors, radio
  control receivers and tachometers. programs/hd44780.s, 11 words, writes to a
  character display. A serial flash and an AVR in programming mode run on
  programs/spi_master.s as it shipped. Rows 45 to 48 of the probe are new. No
  RTL changed.
- **The flash and the AVR need no program.** A flash instruction is a frame of
  the SPI controller. An AVR is programmed with RESET low, so RESET goes on the
  controller's CS and a session is one frame of up to 64 instructions. The 20 ms
  an AVR wants after RESET falls are made by the host, which pushes the count,
  waits, and pushes the rest. The AVR tests run at CLKDIV 40: each half of SCK
  has to be longer than two periods of the part's clock, 1 MHz from the factory.
  Row 45 is model only.
- **The I2S reader stops its clock sooner than lose a byte.** Its PUSH waits,
  with SCK high. A host that falls behind gets every sample whole and three
  bytes to a sample, at the price of a gap in the sound. It reads the left word
  only and starts with the right word, so the first left word begins with WS
  falling.
- **Input capture does not wait for the host.** One byte for every phase of the
  line, counted in looks 2 ticks apart; the line does not wait, so the PUSH does
  not. A phase too long to count gives 255 and the program waits for its end, so
  the bytes stay in step with low and high. Finding a SENT message in the bytes
  and its checksum are the host's, in mockingbird/capture.py.
- **The first phase was counted a look too long.** In Claude's first version the
  path from the waits for an edge to the first look was shorter than the path
  from one phase into the next, so the first phase after a start, and the one
  after a phase too long to count, read 2 to 3 ticks long. A square wave test
  and sigrok's pwm decoder both showed it. The three waits now have delays that
  make the paths the same.
- **The display program makes the display's waits.** A byte from the host is one
  write of four bits, RS, and a number of long waits in its top three bits. A
  write takes 68.4 us at CLKDIV 60 and a long wait 4.92 ms, so the host can push
  as fast as the port goes and never has to time anything but the 40 ms after
  power. The busy flag is not read: R/W is tied low and the program has six
  outputs and no input.
- **The display that judges the program is Claude's own.** sigrok has no decoder
  for this bus. mockingbird/lcd.py has a display that checks the bus times of
  the data sheet at 2.7 V and the waits at every write, and does not take a
  write that breaks one. Tests show that it refuses the same bytes without their
  long waits. Row 48 says proved against a simulated display.
- **Tests.** 16 model tests in tests/test_spi_parts.py, 25 in
  tests/test_i2s_rx.py, 35 in tests/test_capture.py and 34 in
  tests/test_hd44780.py. sigrok's decoders name the flash and AVR instructions
  and the I2S words, and its pwm decoder measures the line the capture program
  timed. test/test_meters_chip.py has two tests: five samples of a microphone
  and a SENT message on two engines, and a start with two characters on a
  display. Every pad against the model on every clock. 1561 Python and 109 chip
  tests pass.
- **What catches what.** Claude's script made every version of the three new
  programs with one change and ran each through the model tests: 265 versions,
  256 caught. The 9 others were read: 5 add or take a tick where the header's
  limits still hold, 3 swap two instructions whose order makes no difference,
  and 1 moves a pin name that no instruction uses. None showed a hole. For the
  capture program one test was added on the way, for the phase after one too
  long to count; the versions it was meant for still pass it, because they stay
  inside the 2 ticks.
- **Cost.** The two chip tests take 0.83 ms, an estimated 1.9 minutes per push
  at gate level; the chip bench is 72.19 ms in all. The four model files take
  about 80 s.
- **Still not checked.** Gate level (the first run is this push). Anything
  electrical: no flash, AVR, microphone, sensor or display has been on the pins.
  The flash and the AVR on the RTL. The right word of an I2S frame. SENT against
  any decoder but Claude's. The display's busy flag and its 8-bit interface.

## 12-27-2026 (LIN slave and LIN listener)

- **Two more programs by Claude.** programs/lin_slave.s, 30 words, answers the
  header of one LIN frame with the response the host pushed.
  programs/lin_listen.s, 28 words, pushes the response of one frame, whoever
  sends it. With the master of row 23 the chip now has both ends of a LIN bus.
  Rows 49 and 50 of the probe are new. No RTL changed.
- **The response waits in the FIFO before the header comes.** A slave has to
  answer within a bit time or two of the identifier, which a host on a serial
  line cannot do. So the host pushes the identifier, the count and the bytes
  ahead of time, and the program compares the identifier it reads with the one
  it holds, by JMP X!=Y, and sends. One identifier at a time, in the order
  pushed.
- **The sync byte is not measured.** The programs pass over it and take the bit
  rate from CLKDIV, as a slave with a crystal does. A master may be 4.6 % faster
  or slower, where LIN allows it 0.5 %. The broken versions show the same thing
  from the other side: 20 changes to how the sync byte is read make no
  difference.
- **The listener takes one frame for each request.** The host pushes the
  identifier and the length, which belongs to the identifier, and gets that many
  bytes. Bytes are records of a known size that way. The price: a response that
  never comes leaves the program waiting, and the host clears the engine when a
  frame is overdue.
- **Two faults found by the tests on the way.** The listener's first version
  waited for a high line before each start bit and lost a first byte of 0x00
  from a sender half a percent fast; it now goes to the start bit as uart_rx.s
  does. Both programs took a bus that was low at their start for a break and
  missed the first frame; they now wait for the bus to rise first. A pad is low
  from reset, so on a chip with a master and a slave this happens at every
  start.
- **Checksums and parity bits are the host's.** As in row 23. mockingbird/lin.py
  builds what the host pushes; sigrok's lin decoder computes the checksum itself
  and agrees.
- **Tests.** 90 model tests in tests/test_lin_slave.py and 45 in
  tests/test_lin_listen.py. Both run on a simulated bus that is low while anyone
  pulls it low. test/test_lin_chip.py has a bus of three engines:
  uart_tx_frames.s as the master, the slave and the listener. Every pad against
  the model on every clock, and sigrok's uart and lin decoders on the bus. 1698
  Python and 110 chip tests pass.
- **What catches what.** Claude's script made every version of the two programs
  with one change and ran each through the model tests: 283 versions. Three that
  passed showed holes in the tests: the slave could have gone on without waiting
  for the count of a response, and the listener could have skipped the wait for
  the sync byte's start bit or waited for the wrong level, since its tests had
  only one length of delimiter. A test was added for each, and now 250 are
  caught. The 33 others were read: 11 add a tick where nothing near is timed, 20
  change how the sync byte is passed over, which the programs read and do not
  use, and 2 turn a jump to a place from which the program goes on the same way.
- **Cost.** The chip test takes 0.73 ms, an estimated 1.6 minutes per push at
  gate level; the chip bench is 72.92 ms in all. The two model files take about
  25 s.
- **Still not checked.** Gate level (the first run is this push). Anything
  electrical: no LIN transceiver has been on the pins. A slave that measures the
  sync byte. Two slaves answering at once. Sleep and wake-up.

## 12-27-2026 (the proofs and the wrong-edit run are in the repository)

- **The verification evidence of the night of 12-22 now sits in verification/.**
  Until today the three formal proofs and the 2,129 wrong edits existed only as
  reports outside the repository, which the entries of 12-23 point to. A reader
  could neither read nor repeat them. Nothing under src/, programs/, test/ or
  tests/ changes, and no test is added.
- **verification/formal/ holds three proofs by induction.** src/fifo8.v equals a
  16-byte queue for every input sequence. src/engine.v does what the tables of
  docs/isa-v0.md and docs/isa-v1.md say for every instruction word from every
  state, waits only for the three documented reasons and recovers with one clr.
  In the chip with 4 engines no FIFO is pushed full or popped empty, the host's
  accept flags are exact for any SCK and CS waveform, a link never copies or
  loses a byte, a drop always sets RX_OVF and a running engine always ticks. All
  three pass on main at 9e1dfc7 in 82, 2 and 10 s. The only assumption is that
  the first clock is a reset clock.
- **The proofs were checked against themselves.** Of 74 designs broken on
  purpose every one is caught, and 4 edits that change nothing pass. All 20
  situations the properties talk about are reachable. The FIFO and engine proofs
  pass with a second proof engine; the chip proof has none, because that run did
  not finish in 40 minutes on 12-22.
- **CI proves them on every push.** .github/workflows/formal.yaml is a job of
  its own beside the tests and the hardening run: about 3 minutes to install
  Yosys, SymbiYosys and Yices and 2 minutes for the proofs and the quick
  reachability runs. test/Makefile and the test workflow are not touched.
- **verification/wrong-edits/ holds the edits, the program that makes them and
  the runner.** make_edits.py gives the same 2,175 edits from src/ again, and
  run_edits.py runs any of them against the suites of the test workflow.
  results.csv has every edit with its result on both dates.
- **The same edits against today's tests.** Of the 1,976 that compile, the
  suites caught 1,751 on 12-22 and catch 1,759 today; 122 are proven to be the
  same circuit and 58 only widen a declaration. 45 passed every suite then and
  37 do now. The six that changed what a legal program does, all in the clock
  divider, are caught by test/test_reach_chip.py, and so are the pin and link
  edits that only the long random run caught then. All 46 aimed edits are caught
  by make. No edit that was caught on 12-22 gets through today.
- **What still passes.** By reading, none of the 37 changes what a host that
  follows the spec sees at the pins: 30 change nothing for any host, 6 are reset
  values that only a host holding CS low through reset could see, and 1 moves
  the program memory write by half a clock. Each has its reason in
  verification/wrong-edits/README.md. The reasons are an argument, not a proof.
- **make does not check the host port's reset values.** 12 edits that delete or
  swap a reset value in src/host_port.v pass make. Only the long random run
  catches them, because there the random test is the first test of the
  simulation and sees the unknown values. No test is added for this here.
- **Still not proven.** The reply bits on MISO, the pin register file, PROG and
  the program memory, and that the model equals the RTL, which the random tests
  hold by simulation. Nothing here is about gate level or timing. Each
  end-to-end sentence is a chain of proven links joined by a written argument.
- **Cost.** One more CI job of about 5 minutes, in parallel. The repository
  grows by about 1 MB, most of it edits.json and results.csv. The rerun took
  about 19 hours of machine time in the cloud.

## 12-27-2026 (DALI with answers, RC-5 receiver)

- **Two more programs by Claude.** programs/dali_query.s, 64 words, sends a DALI
  forward frame and reads the control gear's answer, which programs/dali_tx.s
  cannot. programs/rc5_rx.s, 20 words, reads the RC-5 frames that
  programs/ir_pattern_tx.s sends. Rows 51 and 52 of the probe are new. No RTL
  changed.
- **Every DALI frame gives the host two bytes.** The answer and a mark: 0 for an
  answer, 8 for none, 9 for a broken one. No answer is a normal result on this
  bus, and two control gears that answer at once are how a search finds them, so
  the host has to be able to tell the three apart.
- **The DALI program fills both pages.** A JMP cannot leave its page, so the two
  pages meet where one runs into the other: the look for an answer is the last
  word of page 0, and the last word of page 1 runs into word 0. Fifteen NOPs put
  the words where they have to be.
- **A whole RC-5 frame says so itself.** The program puts two 1s in front of the
  last six bits. In a frame cut short they stand lower, so the host can drop it
  without a count from the program.
- **Two faults found on the way.** The DALI program's first version looked for
  an answer 4 ticks after its last bit and took a slow bus interface's edge for
  one; it now waits 7. The RC-5 program's first version did not read a remote
  control 9 % slow behind a receiver module that shortens its bursts, each of
  which it could read alone; the look at the line now comes a tick later, and a
  test has both at once.
- **A third fault, found in a second review by Claude.** Two control gears that
  answer a search at different times could still be on the bus when the next
  frame began: 95 ticks, 4.9 ms, after the later one's stop bits, where the
  standard asks for 9.17 ms. The program now waits until the bus has been high
  for 32 ticks before its 242 ticks of pause, and the least is 12.9 ms.
- **Measured limits.** DALI: half bits of 75 to 125 % of the nominal, where the
  standard has a receiver take 80 to 120; answers that begin up to 258 ticks
  after the last bit, where the standard's window ends at 208. RC-5: half bits
  of 81 to 137 %, or bursts 333 us longer or shorter; 91 to 119 % with bursts
  167 us longer or shorter, the most that a TSOP322's data sheet gives.
- **Tests.** 39 model tests in tests/test_dali_query.py, on a simulated bus with
  a control gear that reads the forward frames itself, and 32 in
  tests/test_rc5_rx.py. sigrok's dali and ir_rc5 decoders read the same lines.
  test/test_dali_rc5_chip.py runs both programs on two engines, every pad
  against the model on every clock. 1771 Python and 111 chip tests pass.
- **What catches what.** Claude's script made every version of the two programs
  with one change: 351, of which 338 are caught. The first run let 23 pass.
  Seven of those showed holes: a burst too long inside an RC-5 frame, a bus held
  low inside a DALI answer, and a PUSH that waits for a host that does not pop.
  Tests were added. The 13 that still pass were read: they move a wait by a tick
  or two within the limits above, or swap two instructions whose order makes no
  difference.
- **Cost.** The chip test takes 0.59 ms, an estimated 1.3 minutes per push at
  gate level; the chip bench is 73.51 ms in all. The two model files take about
  50 s.
- **Still not checked.** Gate level (the first run is this push). Anything
  electrical: no DALI interface, control gear, receiver module or remote control
  has been on the pins. DALI-2's frames of 24 bits. Whether an answer's times
  are right beyond its edges. RC-6 and SIRC, which this receiver does not read.

## 12-27-2026 (checks for Claude's pull requests; when the chip is hardened)

- **Sessions of Claude open small pull requests from now on, and I merge them.**
  For programs, tests and docs, never for src/ or fpga/. Two new jobs look at
  them, scope and programs. Once both are on main, GitHub can refuse a merge
  while one of them, test, docs or formal is red. gds stays out of that list: it
  does not run when src/ is unchanged, and a required check that does not run
  blocks the merge.
- **scope.** .github/scope.py fails when a commit by Claude touches src/, fpga/
  or info.yaml. Programs, new tests, new decoders and docs other than the spec
  are free. Everything else, such as a changed test or decoder, the spec, the
  proofs and the jobs, needs a line "Changes a check: <why>" in the commit
  message and is shown as a warning. tests/test_scope.py has 54 cases. On the 57
  commits of programs/more-protocols it would have asked for a reason in nine:
  six add proofs, jobs or a test bench, three change what was there.
- **programs.** verification/wrong-programs/run.py makes every version of a
  program with one fault and expects the program's tests to fail. A version that
  passes has to be listed with a reason. rc5_rx.s: 98 versions, 93 caught, 5
  listed. The job runs for the programs that a pull request adds or changes, and
  for a changed test or decoder that at most four programs share.
- **What the review found.** Another session of Claude reviewed the first
  version. scope let through a mark that skips a whole test file and a new file
  that takes a decoder's place. The other tool took a run that had crashed for a
  caught fault. No test held the longest burst that the header of rc5_rx.s
  gives. All of it is repaired, and the cases are tests now.
- **The chip is hardened only when it changes.** gds.yaml now starts on a push
  that changes src/ or info.yaml, or by hand. Of its 33 runs since 12-08, 28
  were on an unchanged chip, at about 3.2 hours each. The change went in with
  the push of programs/more-protocols and overtakes sixteen entries of this
  date: they say of the gate level "the first run is this push", and no such run
  started. The 22 new chip tests have passed in a cloud session, on main's
  netlist with layout delays at the slow corner. Tiny Tapeout's own gate-level
  job had not run them when this was written. It will with the next change to
  src/, or when I start it by hand.
- **Still not checked.** A pull request runs its own copy of the workflow files.
  One that changes .github/ could switch a job off, and GitHub counts a skipped
  job as passed, so those changes have to be read before a green mark counts.
  New test code could spoil the tests that run after it; scope sees only an
  assignment into a module. What Claude writes and I commit on a branch of mine
  is seen only if the message names Claude. A change to asm.py, model.py or
  bench.py, which all or most programs use, starts no run of wrong versions.

## 12-27-2026 (Biphase mark code: USB Power Delivery and Qi, in part)

- **Two more programs by Claude.** programs/bmc_tx.s and programs/bmc_rx.s, 29
  words each, send and read biphase mark code. USB Power Delivery's packets use
  it at 300 kbit/s and a Qi receiver's packets at 2 kbit/s, so rows 53 and 54 of
  the probe are new, both "fits in part". No RTL changed.
- **In part, because this is the line code and not a port.** The host makes and
  checks symbols, CRC and checksum (mockingbird/bmc.py). A USB Power Delivery
  port has to answer every message within 1 ms, perhaps much less, with a packet
  of 21 pushes. Through the SPI host that is unlikely without a fast
  microcontroller, and nobody has tried. Qi's way from the transmitter to the
  receiver is another code.
- **The host sends levels, not bits.** For each bit it sends the line's level in
  the bit's second half. The program makes the first half as the inverse of the
  half before, which it reads back from its own pad. So the sender needs a
  bidirectional pad.
- **The receiver marks the end of a frame.** Its last byte holds the bits left
  over and a 1 below them. A frame that ends with a full byte gets a mark of its
  own; the first version left that case open, and the host could not have told a
  mark from data.
- **Measured limits.** 240 to 340 kbit/s, where the standard allows 270 to 330;
  every falling edge 500 ns early or late at 300 kbit/s; 7.5 us between frames,
  where there are 25.
- **Tests.** 24 model tests in tests/test_bmc_tx.py and 23 in
  tests/test_bmc_rx.py. sigrok's usb_power_delivery decoder names three packets
  and their CRC, its qi decoder two and their checksums. test/test_bmc_chip.py
  runs two senders and two receivers on all four engines, every pad against the
  model on every clock. 1820 Python and 112 chip tests pass.
- **What catches what.** Claude's script made every version of the two programs
  with one change: 272, of which 10 still pass the tests: four spare ticks
  before a frame begins, a jump to the next word, and five swaps of two
  instructions whose order makes no difference. The first run let 23 pass.
  Thirteen of those moved times that the tests did not hold, or showed a hole: a
  full FIFO at a frame's end. Tests were added.
- **Cost.** The chip test takes 1.07 ms, an estimated 2.4 minutes per push at
  gate level; the chip bench is 74.59 ms in all. The two model files take about
  13 s.
- **Still not checked.** Gate level (the first run is this push). Anything
  electrical: no USB-C port, CC line driver, Qi coil or detector has been on the
  pins. Neither standard was read, only pages by Texas Instruments and NXP.

## 12-28-2026 (the model, the netlist and the host port are proven)

- **Three more proofs by Claude, and the older evidence made again for the chip
  with the CRC instruction.** Nothing under src/, programs/, mockingbird/, test/
  or tests/ changes. No fault was found in the RTL, the model or the netlist.
- **The Python model and the RTL are the same machine** (verification/model),
  for every program, every input and every host command, at every clock from a
  reset on. Until today only the random test said so, for the programs it drew.
  One case is left out: a host that lowers CLKDIV on a running engine, which the
  spec tells it not to do.
- **The netlist is src/ in gates** (verification/netlist). What a hardening run
  made does what src/ does, for every input, at every clock from a reset on.
  That is proven for the run on main at 9e1dfc7 and, by the new workflow
  netlist.yaml, for the one on 576908e, which has the src/ of today. Once the
  workflow is on main it does this after every hardening run.
- **The SPI host port is proven from its pins** (verification/formal/host.sby),
  for any number of frames and for a host that does anything the timing rules
  allow, at any phase to the core clock. Every frame of 24 bits gives its
  command once, with the bits the host sent, and the host reads the right reply.
- **The spec gets two rules for the host and a tighter form of a third,** at the
  end of docs/isa-v1.md, where no line number moves. The proof needs them, and
  an ordinary mode 0 host keeps all three. SCK is low for 2 clocks before CS
  falls, and it does not rise together with CS. MOSI holds until the port has
  sampled the SCK rise.
- **The proofs had holes at first, and they are closed.** A planted fault showed
  one, a review by a second Claude session the others. The netlist's proof, for
  example, took a gate input that is connected to nothing for 0, and so did
  `run_edits.py --equal`, which has been here since 12-27. Its results of that
  day all stand. Now the proofs notice all of 188 faults planted in the model
  and the RTL, 902 changes of one register in one case, and 52 faults planted in
  the netlist.
- **The broken designs and the wrong edits, again for this RTL.** The engine
  proof catches 53 broken designs, 26 of them new, with a fault in the CRC
  instruction. Of 2,347 small wrong edits to src/ a test catches 1,946, and 168
  do not compile. 134 are the same circuit, and for 85 the new harmless.py shows
  that a host that rests during a reset sees no difference. 14 are left. Four of
  them are gaps in the tests, which the proof of the model stops, and the README
  gives a reason for each.
- **Cost.** The formal job needs one more Python package, z3-solver, and takes 8
  minutes on GitHub in place of 3. The netlist proof takes 2 minutes in a
  workflow of its own, so it cannot turn a hardening run red.
- **Still not proven.** That the model and the RTL do not share a misreading of
  the spec: the engine proof is against the spec's tables, the rest rests on
  tests. Anything about time within a clock: that is the timing report's.

## 12-28-2026 (the test job runs its suites side by side)

- **test/run_all.py runs every suite, as many at once as the machine has
  cores.** The test job on GitHub ran them one after another. With the tests of
  12-27 that took 22 to 45 minutes, and since today main refuses a merge until
  this job and four others are green. Each file of Python tests and each bench
  is now a process of its own. The first run on GitHub took 13 minutes. In a
  cloud session with 4 cores it is 11 to 12.
- **Nothing is left out.** That was my condition. On main at 47af30a the old job
  and the new one ran the same 2,183 tests by name, with the same result for
  each: 2,175 pass and 8 are skipped. New are the 12 tests of the script itself.
  No other test, no decoder and no bench is changed, and the job is still called
  test.
- **It still goes red.** With one failing test planted in each of the 113 suites
  the job failed and named all 113. The order of the chip benches could matter
  for 188 of the wrong edits in verification/wrong-edits, which only a later
  module of the shared simulation had caught. Run again with the modules on
  their own, all 188 are caught.
- **When a suite fails.** When a test in it fails, when it ends with an error or
  without a result, and when it takes five times as long as it should: then the
  simulator hangs and is stopped. A hang used to cost the 6 hours that GitHub
  gives a job. Endless loops planted in the chip, in a bench and in a Python
  test were stopped after 7.5 to 12.5 minutes.
- **What is different.** The modules of the chip bench shared one simulation, so
  a module could find in the program memory what the one before it had left. Now
  each starts with a memory that nobody has written. A suite that fails no
  longer hides the ones after it. No waveform is kept with the results.

## 12-28-2026 (USB listener and quadrature decoder: limits, and two pads)

- **Where these come from.** A session of Claude that had written none of the
  programs compared 27 of them with their protocols' own documents: those that
  no sigrok decoder reads, those that only a decoder for signals in general
  reads, and every receiver. It found no wrong level, bit order, framing, parity
  or checksum, one limit that was not stated and two smaller things. Another
  session ran every one-fault version of all 59 programs and found two more.
  This entry has the two programs that matter most.
- **programs/usb_rx.s drove two pads.** Pads keep their direction over a new
  program, and the listener never let go of D+ and D-: after can_tx.s,
  manchester_tx.s, wiegand_tx.s or centronics.s the chip went on driving the
  lines that it was to listen to. Now its first word is OUT DIR DP, 2, which
  takes two 0s from the OSR that CLR has cleared. Started with RUN alone, where
  the program before stood at word 0 with 1s in OSR, it drives the lines; the
  header says so and a test shows it. Two SETP DIR would not need OSR. They fit
  in the 32 words in two ways, and each made the range of senders narrower. The
  wait for idle lines does the same as before in a word less, so the program is
  still 32 words in one page. A new test fails with the old program.
- **programs/usb_rx.s and edges that are not on time.** Its tests had every edge
  of a sender in its place. The standard also has a receiver take edges that are
  off by 75 ns in a device and by 152 ns in a hub's port. With every second edge
  moved, the listener takes 75 ns over the whole range of senders and 152 ns
  only from one that is at most 1 % fast or 1.25 % slow, where 1.5 % is allowed.
  The header, row 12 and its note say so, and new tests pin both from both
  sides.
- **A wrong packet with a right CRC.** Beyond those limits 14 of 268 packets
  that were read wrong still had one: eight bytes of ff came out as two. It is
  in note 12 for whoever writes a host.
- **programs/quadrature.s promised too much.** 6 ticks to a quarter of a period
  are not enough for every encoder: one that turns round three times in six
  quarters can lose counts for good. 7 are not enough for one that rocks over
  one edge of A at 0 and 255. At 8 ticks, 62,500 periods a second at CLKDIV 25,
  every walk tried is right. At 6 every walk with at most two turns in six
  quarters is. The header and row 36 say both, and tests hold both. Its words
  did not change.
- **Wrong versions.** Both programs have their lists in
  verification/wrong-programs: 250 versions, 234 caught, 16 listed with a
  reason.
- **One line in tests/test_wrong_programs.py.** It took the first program that
  has a list and rewrites a SET in it. programs/quadrature.s is now the first
  and has no SET, so the test takes the first that has one.
- **Tests.** Eleven more: 2008 Python and 114 chip tests pass, and so do the
  engine, FIFO, long and outside benches.
- **Still not checked.** The listener was not changed to take 152 ns at 1.5 %;
  nobody has looked whether it could in 32 words. Table 7-10 of USB 2.0 itself
  was not read: the two figures are from USB 1.1 and from data sheets of two
  chips. No encoder has been on the pins.

## 12-27-2026 (the freeze is reopened once, for a CRC instruction)

- **The chip gets one more instruction, CRC, and nothing else.** The freeze
  entry of today said that nothing under src/ changes. I reopened it after a
  trial of the change in a scratch copy, and it closes again when this branch
  is merged. Opcodes 10 to 15 stay reserved.
- **Why.** The engine has no XOR, so no program on it computes a CRC and the
  host has to. The host is too slow to answer in time: a CAN receiver
  acknowledges a frame about one bit after its CRC, and a USB device answers a
  packet within a few bit times. In the trial a CAN node and a low-speed USB
  device checked the CRC and answered by themselves, within limits.
- **What it is.** A 16-bit register in each engine that takes in one bit per
  instruction, from OSR, ISR or a pin. The polynomial is config register 7,
  POLY, the last free one. MOV reads the register a byte at a time. The full
  text is in docs/isa-v1.md, "CRC register".
- **One general register and not one CRC.** The polynomial's highest set bit
  gives the width, so every CRC of up to 16 bits works: CAN, USB, Modbus,
  1-Wire and SD commands. CRC-32 does not fit. A plain XOR instruction was
  tried too. It costs a quarter as much area, but the registers of an engine
  then only hold an 8-bit CRC.
- **What it costs, from the trial.** 2.4 % more cell area before placement and
  32 flip-flops per engine, 5,834 in all. The longest path stays the program
  read. The hardening run of this branch gives the real figures.
- **Tests before the RTL.** The spec, the model, the assembler and the tests
  are on the branch first, and the tests fail until src/engine.v and
  src/project.v have the change: all 26 engine tests and 3 of the chip tests.
  The engine proof is added once they pass. Twelve published CRCs are the
  outside check.
- **The random chip test has a new fixed seed,** 12 in place of 11, and new
  minimum counts, because the new instruction changes every random program.
- **When it is dropped.** If the branch is not green on January 1 it is not
  merged, and the chip stays as it is on main.

## 12-28-2026 (two chip tests for the last gaps that the wrong edits showed)

- **Four of the 14 wrong edits that no test caught were gaps in the tests.** Two
  new tests in test/test_host_timing_chip.py, by Claude, catch them. They work
  at the pins, so the gate-level job runs them too.
- **An SCK fall just before CS falls is no part of the frame.** The spec asks
  for 2 clocks between the two. The synchronizer may take the SCK edge one clock
  late, and the port then sees 1. A simulator takes no edge late, so the test
  itself lowers SCK 1 clock before CS.
- **MISO reads 0 from a reset in the middle of a frame on.** This test also
  catches four edits to reset values that only the long random run caught. Those
  that `make` still passes make no difference that a host can see. That is
  proven.
- **The edit list is written again,** because the two comments that came back to
  src/engine.v moved the places of 834 edits. The 2,347 edits are the same. A
  test now catches 1,950 of them. 10 are left, and none of these is a gap in the
  tests.
- **Cost.** The two tests take 0.013 ms, a few seconds at gate level.

## 12-28-2026 (HC-SR04 and MP34DT01-M: times that the host has to keep)

- **From the comparison of 27 programs with their protocols' documents** (the
  entry on the USB listener above). Two headers did not say what the sensor asks
  of the host. No word of a program changed.
- **programs/pulse_width.s.** The data sheets of the HC-SR04 want 60 ms between
  two triggers. The program does not keep that time, and now says that the host
  has to. The 38 ms for an echo with nothing in range were in no data sheet and
  are gone from the header, the probe and mockingbird/pulse.py.
- **programs/pdm_rx.s** now says that an MP34DT01-M's first 10 ms, 1303 bytes,
  are not valid.
- **Wrong versions.** Both programs have their lists in
  verification/wrong-programs: 130 versions, 118 caught, 12 listed with a
  reason.
- **Tests.** None new: 2008 Python and 116 chip tests pass, and so do the
  engine, FIFO, long and outside benches.
- **Still not checked.** No ranger and no microphone has been on the pins.

## 12-28-2026 (10 Mbit Ethernet: a sender, and two old sentences corrected)

- **10 Mbit Ethernet is not out of reach.** The entry of 12-07 on the clock says
  that it fits at neither clock, and the one of 12-27 on Manchester that it
  still does not fit. Both rest on row 13 of docs/flexibility-probe.md, which
  Claude wrote and which was wrong. They stay as they were written; this entry
  corrects them.
- **What the old reasoning missed.** It counted on one engine, which cannot code
  a bit and fetch the next byte in the same 6 clocks, and on a FIFO that is
  empty when the frame begins. But two engines can share a pin, one for each
  half of a bit, and with the links of 11-30 the other two make the queue
  longer: the length N and 81 bytes wait in the chip before the first bit goes
  out.
- **programs/eth_tx.s, 54 words, by Claude, on the chip as it is.** The chip
  makes the preamble, the start of frame delimiter, the Manchester code, the end
  of the frame and an enable for a line driver, and between frames the link
  pulses. Row 13 and its note are new.
- **It needs a clock of 60 MHz,** where half a bit is 3 clocks. The chip stays
  constrained and signed off at 50 MHz. The slow corner of its layout is 88.05
  MHz (GitHub run 52336112353), but nothing has run at 60 yet, neither at gate
  level nor on a board. At 50 MHz half a bit is 2.5 clocks. A trial by Claude
  made halves of 60 and 40 ns there and sent 92 bytes; every edge was 5 ns off,
  and that version is not in the repository.
- **What it does not do.** A frame ends at 108 bytes, where the standard allows
  1518, because the line takes a byte in 48 clocks and the host port brings one
  in 196. The host works out the check sequence, which has 32 bits; the CRC
  register has 16. The sender takes all four engines, and there is no receiver
  yet.
- **Tests.** 27 model tests hold both pins to the definition on every clock and
  the limits from both sides. On the RTL frames of 64 and 108 bytes go through
  the host port at its fastest; the line is the definition's, every pad the
  model's, and sigrok reads the bits. Of 234 versions with one fault 215 are
  caught, and the other 19 have a reason in verification/wrong-programs. For
  link_pulse.s, whose header changes, all 36 are caught.
- **One change in tests/test_wrong_programs.py.** It took the first program that
  has a list and puts one more word in front of it. eth_tx.s is now the first
  and its first page is full, so the test takes the shortest one. Of 15 faults
  planted in run.py the same 13 make it fail as before; the other two change no
  verdict.
- **Totals.** 2036 Python and 117 chip tests pass, and so do the engine, FIFO,
  long and outside benches. 8 tests against an EEPROM model are skipped, as on
  main, because its file is not in the repository.
- **Still not checked.** Gate level, a layout's delays at 60 MHz, a board, a
  line driver and transformer, and another Ethernet port. IEEE 802.3 itself was
  not read: the numbers are from the pages that mockingbird/ethernet.py names.

## 12-28-2026 (10 Mbit Ethernet: a receiver, and one chip as a port)

- **programs/eth_rx.s, 32 words, by Claude, on the chip as it is.** One engine
  reads the line and the other three make the queue longer. The host pops while
  a frame comes in, so 150 bytes get through. It finds the end of a frame in a
  POP that finds nothing, because the line is four times as fast as the host
  port.
- **One chip sends and receives, one at a time.** eth_tx.s goes into engines 1
  to 3 and eth_rx.s into engine 0. The host turns the chip round with START and
  LINK and loads nothing again. START counts from the next CLR, so it is written
  ahead, and the turn itself is 5 frames of the host's port to send and 4 to
  listen, 16 and 13 us. Frames may have 107 bytes in and 108 out.
- **60 MHz, as for the sender.** The chip stays constrained and signed off at 50
  MHz. The slow corner of its layout is 88.05 MHz (GitHub run 52336112353), but
  nothing has run at 60 yet, neither at gate level nor on a board.
- **Edges may be 8.2 ns off their place, and a receiver should take 13.5.** The
  program times a byte from one edge, and the chip sees an edge up to a clock
  late, so 8.3 ns is the limit at 60 MHz. A sender's clock that is off takes
  from the same margin: 6 ns are left at 0.5 %, 0.3 ns at 2 %. More would need a
  second engine that weighs many edges. A long or noisy cable can be too much
  for this receiver.
- **A second session checked both programs from the protocol alone.** It did not
  see how they were made or tested. On a clean line it found no wrong bit and no
  wrong time, but seven places where the receiver's header said too much or
  nothing. One was a fault: a first preamble bit that is wrong, which a
  transceiver's data sheet allows, lost the frame. The search for the start of a
  frame looks once more now and takes it. The others are limits, and the header
  and the tests have them now: 0 1 1 counts as the delimiter, bits left over
  come as one more byte, the receive-only table sends no link pulses, a sender
  that is 2 % fast gets one byte less through, a frame that the host gives up
  takes one more turn, and after its own frame the port is deaf for 15.5 us,
  where an answer may come after 9.6.
- **The wrong versions made the program shorter.** In the first round 36 of 166
  got through. They pointed to instructions that changed nothing and to cases
  that no test had, such as a preamble that breaks off or a host that lets the
  next frame in too late. The program went from 36 words to 32 and fits one
  page. Of its 157 versions with one fault 147 are caught, and the other 10 have
  a reason in verification/wrong-programs.
- **Tests.** 52 model tests for the receiver and 23 for both programs on one
  chip and on two. On the RTL one chip gets an ARP request and a ping and
  answers both. The answers are made by the test, in the place of a host. The
  edges that come in are moved by 8.2 ns, every pad is the model's, and sigrok
  reads the frames both ways. mockingbird/ethernet.py has two new functions,
  which turn its line into edges that can be moved; what was there has not
  changed.
- **After a frame that came in the chip does not hear for a long time.** The
  host is slower than the line, so the POP that finds nothing comes 2.5 us late
  for each byte of the frame, and only then does the host push the byte that
  lets the next frame in. After 64 bytes the next frame is heard if it begins
  168 us later, and lost at 164.5 us and at the 9.6 us that the gap may be.
  After 150 bytes it is 380 us. With bytes pushed ahead two frames 9.6 us apart
  both come, but as one piece of up to 157 bytes, without a mark between them. A
  review of the pull request by another Claude session found that no file said
  this, nor that frames of less than 64 bytes reach the host. Both are in the
  header now, and four new tests hold the numbers.
- **What it does not do.** The host checks the check sequence and drops frames
  that are too short. The chip does not hear while it sends or turns round, does
  not notice a collision, and loses the end of a frame that is too long, with
  RX_OVF set.
- **Totals.** 2112 Python and 119 chip tests pass, and so do the engine, FIFO,
  long and outside benches. 8 tests against an EEPROM model are skipped, as on
  main, because its file is not in the repository.
- **Still not checked.** Gate level, a layout's delays at 60 MHz, a board, a
  line receiver and transformer, and another Ethernet port. IEEE 802.3 itself
  was not read.

## 12-28-2026 (recordings as tests of the receiving programs)

- **What was missing.** In the tests of a receiving program its lines came from
  a sender that Claude wrote, like most of the programs. A wrong idea of the
  protocol could be in both, and no test would show it.
- **32 recordings now go through 16 programs, 31 of real devices and one of
  generated LIN traffic.** UARTs at four speeds, a GPS receiver, MIDI, Modbus,
  CAN, LIN, DMX512, DALI, a USB mouse, USB Power Delivery, SPI, I2C, a card
  reader, three remote controls and five sensors.
  tests/test_recorded_devices.py plays each at its full length into the
  unchanged program on the model. What the host pops has to be what sigrok's
  decoder reads in the same file, and every checksum has to be right.
- **Four programs answer, too.** i2c_target.s and spi_target.s stand in for the
  recorded device: at every rise of the clock SDA and MISO have to be as that
  device had them. dht22.s and dali_query.s stand in for the recorded
  controller.
- **On the RTL** a part of four recordings runs at the same time, one on each
  engine, at the recorded speed (test/test_recordings_chip.py).
- **The files are in the repository,** 92 kB in tests/recordings, unchanged from
  sigrok-dumps at a fixed commit, public domain by its README. The page beside
  them gives source, author and hash of each file, and what was left out and
  why. A check that has to pass before a merge should not depend on another
  server.
- **How much they catch.** Alone they fail 1,094 of the 1,844 one-fault versions
  of the 16 programs. They come on top of the programs' own tests.
- **Two faults found, not cured here.** i2c_target.s loses its place when SCL
  pulses once between a STOP and the next START. For Qi, the CLKDIV in the
  header of bmc_rx.s and the reader in mockingbird/bmc.py find at most 14 of 42
  recorded packets. Both get a pull request of their own.
- **Cost.** 8 s for the Python tests, 1.04 ms of simulated time for the chip
  test.

## 12-29-2026 (a request for a guest program, and a command that shows the pins)

- **Every program here was written by somebody who knows the chip.** Whether the
  documents are enough for anybody else has never been tried. I ask for one
  program from a guest, a person who has never seen the chip, written from the
  documents alone: docs/guest-program/README.md.
- **A guest needs git and Python and nothing else.** mockingbird/run.py is new.
  `python -m mockingbird.run program.s --push 0x55` assembles one program, runs
  it on the model with a host as fast as the real port, and prints the levels of
  every pin that moved with how long each lasted, a chart, and where the engine
  stands. Inputs get their levels from --drive, --loop and --pullup, and --vcd
  writes a waveform file. The command only watches mockingbird/model.py:
  tests/test_run.py runs every program in programs/ through the command and
  through the bare model, at its own speed and at CLKDIV 1, and compares all
  sixteen outputs, the eight directions, the input levels and the popped bytes
  on every clock.
- **Five protocols to pick from,** none of them in programs/: IrDA SIR, a
  command on the Apple Desktop Bus, an HDQ write, an SDI-12 break and command, a
  DCC packet. docs/guest-program/protocols.md gives each its public definition
  and what "works" means, in numbers from Vishay's document 82513, Microchip's
  AN591, Texas Instruments' SLUA408A and SLUS465E, SDI-12 version 1.4, and the
  NMRA's S-9.1 (the draft of 06-16-2026) and S-9.2. The 1 % on an SDI-12 bit is
  mine and is marked so.
- **How a result is recorded was fixed before anybody was asked:**
  docs/guest-program/record.md. The program as sent, the form word for word,
  every question and answer, a check line by line, and all of it published
  whatever comes out. The result is one of five words by rules that the page
  gives. A guest can take a result back until 01-18-2027; it is then counted as
  withdrawn and nothing of it is shown. One or two guests are not a
  measurement, and the page says what I will not claim.
- **A guest works from the tag guest-1,** a frozen copy, because the chip is
  about to change.
- **Tried without a person first.** Two sessions of Claude that had not been
  shown the chip did protocols 2 and 5 from a fresh clone, with the reading list
  alone. Both programs meet the list. The request and the command were repaired
  from what they reported. The chip's documents were not: where those were thin
  is written down and held back until the guests are done, and record.md has the
  file's SHA-256.
- **Still not checked.** No person has tried the request. That each of the five
  fits the chip rests on rough programs of Claude's, 11 to 26 words, that are
  not in the repository. A session of Claude that gets through says nothing
  about a person's evening.
- **Cost.** 38 tests in tests/test_run.py, Python only, about six seconds.

## 12-28-2026 (CRC instruction hardened; I/O pads kept out of synthesis)

- **The CRC instruction is hardened and merged, and the freeze is back.** The
  run on 576908e, against main before it: 65.62 % fill (64.12), 2.3 % more cell
  area, 5,834 flip-flops (5,706), 7.02 ns of slack at the slow corner (6.50), no
  set-up or hold miss. At gate level 102 chip tests pass and the same 12 as
  before are skipped. It was GitHub's first gate-level run of the 22 tests that
  came with the programs of 12-27.
- **src/config.json gets one setting, EXTRA_EXCLUDED_CELLS, with the pattern
  sg13cmos5l_IOPad*.** Two comments come back to src/engine.v with it. The logic
  does not change.
- **What went wrong.** I had pushed these two comments after the RTL (dbcd73d),
  and the hardening stopped after five minutes: "[GRT-0010] Instance _39555_ is
  not placed". The text without them (576908e) went through, and I merged that.
- **Why.** LibreLane 3.1.0 gives ABC, which picks the cells, the I/O pads of the
  process together with the standard cells. ABC took a pad of 80 by 180 um as a
  large buffer, and a pad cannot be placed among standard cells. Which text
  draws one is chance, because an edit in src/, even a comment, can change the
  order in which ABC works. Of 21 versions that differ only in blank lines, 2
  drew one, and both stopped the same way. No bad chip comes of it, but every
  later edit would have drawn again.
- **Cost: none to be seen.** Three trial layouts by Claude with the setting fill
  65.6 to 66.8 % and reach 72 to 87 MHz at the slow corner. Without it, two
  trial layouts and GitHub's run on 576908e give 65.6 to 67.2 % and 67 to 77
  MHz. The text alone moves a layout that much.
- **Merged only when green.** The netlist is a new one, so the hardening run of
  this branch decides. The proof and the simulation of the final netlist wait
  for it.
- **Still not checked.** Precheck and gate level with the setting: this branch's
  run is the first. The pattern goes by the names of the pads. If the process
  files rename them, the fault can come back, as loud as before.

## 12-28-2026 (the numbers in the docs are checked against the repository)

- **A script now works out the numbers that the docs state.** I asked Claude
  for more checks on what it writes. One of the three it proposed is this:
  verification/numbers/check.py, by Claude, finds the numbers in
  docs/flexibility-probe.md, the README files and the program headers that
  the repository can give again, and fails when a sentence and the files
  differ. tests/test_numbers.py runs it in the test job.
- **What it works out.** The words of a program from the assembler; wrong
  versions made, caught and passing from run.py's rules and the lists in
  verification/wrong-programs; the wrong edits from results.csv; the host
  port's byte rates from the model; a tick's length from its CLKDIV. 207
  numbers found, 149 worked out.
- **Three sentences in the probe were wrong and are corrected.** Row 16:
  programs/i2c_target.s is 64 words, not 63 of 64. The entry of 12-18 says 63
  too and stays as written. Row 19 and its note: programs/uart_rx_parity.s is
  16 words, not 17. Both were wrong on the day they were written. Row 52: 93
  of the 98 wrong versions of programs/rc5_rx.s are caught and 5 pass, not 92
  and 6; a test of 12-28 caught one more.
- **Fourteen rows have a count of wrong versions that run.py no longer
  makes.** Rows 2, 7, 8, 9, 15, 16 and 17 were counted before run.py's rules;
  rows 11, 34, 35, 44, 47, 48 and 51 are off by one to three. Their programs
  have no list yet. The script names the fourteen and does not fail on them;
  any other count that run.py does not make is an error.
- **A review on 12-29 found that the first version passed over what it could
  not read.** A second reader put wrong numbers into other wordings, "18 and
  17 words", "30 broken versions all caught", three program headers, and the
  script stayed green. It now takes every number before "words" and every
  sentence with "caught" or a number before "versions"; one that it cannot
  read or explain is an error. No further number in the probe was wrong.
- **The script is tested the same way as a program.** Each of the 149 numbers
  and each count of wrong versions is made one more in a copy of its file,
  and the script has to call it wrong; so with every wording of the review.
- **Still not checked.** A rate beside its CLKDIV is held only to a whole
  number of ticks, so half the rate passes. A size or a count in words the
  script does not look for is not seen. Times and windows that tests measure,
  the numbers of the proofs, the hardening figures, and the two logs. The
  script prints this list at every run.

## 12-28-2026 (six programs written a second time and compared with the first)

- **Why.** Claude wrote most of the programs and their tests. A test by the
  author of a program checks what the author understood, so a protocol that
  was misread can pass every test. For six programs a second writer that had
  seen neither program nor tests wrote the same program from the protocol's
  definition, and the two were run side by side on the model.
- **The six:** uart_rx_parity, rc5_rx, bmc_tx, can_rx, ps2_tx and i2c_target.
  A second writer got the two ISA documents, the assembler, the model, what
  the protocol's documents say with the sources named, and a sheet with the
  pins and the host's bytes. All of it is in verification/two-writers, with
  the second programs, which are not part of the entry.
- **On whole frames that begin on an idle line every pair does the same.**
  All 256 UART bytes good and bad, 207 RC-5 frames, 130 CAN frames with the
  same bytes for the host, the PS/2 clock at every corner, 16 I2C transfers
  and 60 runs of random traffic. The two BMC senders are equal clock for
  clock. No frame format was read wrongly.
- **30 differences, and seven of them are shortfalls of the first programs:**
  the second program does what the definition asks and the first does not.
  Three are not in the first program's header. uart_rx_parity takes a short
  low pulse for a start bit and then loses good frames that follow within 10
  bit times. can_rx, started in the middle of a frame, loses the next whole
  frame at 47 of 143 places, where its header says it cannot. can_rx pushes
  a stray byte on a short pulse. Two are in the header in part: i2c_target
  after a START or STOP inside a byte, uart_rx_parity after a stop bit of 0.
  Two are stated: ps2_tx with no device, bmc_tx when the first byte carries
  one bit. In two places the second program does less. The other eight are
  times that the definition leaves open. The README has each.
- **No program changes here.** The seven are a list for later pull requests.
  The second i2c_target handles the broken transfers in the same 64 words,
  at the price of holding SCL at every ACK.
- **A review found two of the seven.** The first version of the comparison
  said "same" for the false start and for the start in mid-frame, because it
  tried one distance each. A second Claude session that reviewed the pull
  request tried others. So a "same" line says that the inputs that were
  tried show no difference, and not more.
- **Can the comparison say "different"?** 120 one-change wrong versions of
  the six first programs were put in their place. For 77 it says so itself,
  for 2 a limit is broken, for 18 only a number in the report changes, and
  23 it does not notice. It is weakest for i2c_target, 8 of 20, and it does
  not replace a program's tests.
- **What this does not show.** Both writers are Claude, so a misreading that
  both bring is not found. The definitions are a reader's notes and have
  gaps. The sheet comes from the first program's header. Six of 45 programs.
- **Cost.** tests/test_two_writers.py repeats the comparison in the test job,
  2.5 minutes here and more on GitHub, and fails when one of the six programs
  changes what the comparison sees, until the new result is read and
  committed.

## 12-28-2026 (chip tests written from the spec alone)

- **81 more chip tests by Claude, written from docs/isa-v0.md, docs/isa-v1.md
  and docs/info.md.** Until they were done, the session that wrote them had not
  opened the RTL, the model, the proofs or the other tests, except test/tb.v,
  test/Makefile and the class in test/test.py that sends a host frame. The
  proofs left one thing open: that the model and the RTL share a misreading of
  the spec. These tests are a second reading of it.
- **All 81 passed the first time they ran on src/.** The files were frozen and
  their hashes written down before that run, and they are here as they were
  then: test/test_spec_only_chip.py and its bench, test/spec_bench.py. They use
  the pins only. They are the tests of the chip of the tag chip-v1: every test
  checks the ID byte 0x4D, so a later chip with another ID needs changed tests,
  which are then no longer these. tests/test_spec_only_frozen.py holds the four
  files to their hashes, which are at the top of docs/promises.md.
- **What they hold.** docs/promises.md splits the three documents into 178
  promises about pins, clock edges, registers, FIFOs, links, the CRC register
  and the host port. Each has a test, with values worked out from the text. One
  test runs random programs on the chip beside a second model,
  test/spec_chip.py, which is written from the same text.
- **No sentence was wrong, and 15 were unclear.** For 13 of them the tests had
  to take one of two readings, and the chip has the same one every time. A new
  section at the end of docs/isa-v1.md, "Sentences made exact", gives each its
  one meaning. docs/info.md spoke of one engine; now it says that there are four
  and that they can be linked.
- **Do they notice a fault?** Of 300 wrong edits to src/, drawn at random from
  those that the other suites catch, these tests alone catch 296. The other 4
  make no difference at the pins: 3 are proven harmless, and for 1 that is
  Claude's reading of the RTL. They also catch one of the 10 edits that no test
  caught, a divider counter with a 17th bit. The ids and the result of each run
  are in verification/spec-only/, with those of the broken second models.
- **Cost.** 6 to 8 minutes of one core in the test job, up to 14 on a slow
  machine, as a suite of its own, "long spec". The gate-level job does not run
  them.
- **Two tests came after the RTL was read.** Two sentences of "Sentences made
  exact" had no test among the 81: that MISO is 0 on clocks beyond 24, and the
  9th bit of a reply when SCK is high for 1 clock. Claude's review of the pull
  request found that on 12-29, with two wrong edits that all 81 passed. Both
  sentences were written with the RTL open, and so is
  test/test_spec_only_added.py, which holds them and fails on both edits. In
  that 9th bit the second model has a 1 and the chip a 0.
- **Still not checked.** The writer is the same AI that wrote the spec pages,
  the project's model and most of the other tests, so a misreading that all of
  them share is not found by this. One session wrote the tests and the second
  model, so a misreading of its own would be in both. That it had not seen the
  chip rests on the instruction it was given and on its own list of the files
  it opened, which is not in the repository. It had seen short notes on earlier
  checks of the chip, which said that they had found no fault, though nothing on
  how the RTL works. Left out: gate level, and in the random test CLKDIV writes
  to a running engine and IN past pin 15.

## 12-28-2026 (input edges between two clocks, and the SPI target's 60 ns)

- **What was missing.** In most tests an input moves right after a clock. In a
  few it moves at a place between two clocks that the test chooses:
  tests/test_eth_rx.py, the quarter clocks of tests/test_uart_fast.py and
  tests/test_usb.py, the host's pins in test/test_host_timing_chip.py. In all of
  them the clock that follows an edge catches it. An edge that comes just at a
  clock is caught by this one or by the next, so of two lines that move together
  one may be seen a clock before the other.
- **All 48 programs that look at a pin now run with such edges.**
  tests/test_late_edges.py takes 84 tests from 43 of the programs' own files and
  runs them with a coin for every edge on every pin: caught by the next clock,
  or by the one after it. All pass. Claude tried 20 coins, and the test keeps
  one. Its last test fails when a program that looks at a pin is not loaded by a
  test in which an edge came late, so a new program has to be added to the
  table.
- **Not in it: the tests that hold the last value that works.** An edge right
  after a clock waits longest to be caught. So a limit counted in whole clocks
  has the late edge in it, and the coin would add the same clock twice. One test
  of the I2C target is left out for another reason: in some runs its controller
  sets SDA 40 ns before SCL rises, where the standard asks for 100, and with the
  coin one run reads a wrong bit. With 100 ns that run passes.
- **The Ethernet receiver is in it with a sender at the chip's own speed.** Its
  tests have the line in nanoseconds, at any place between two clocks, where the
  next clock catches an edge. In step with the chip no coin breaks a frame, at
  12 places with 20 coins. With a sender 100 ppm off and a coin for every edge,
  frames of 64 bytes are lost at 4 of 12 places and a frame of 1,518 bytes at
  all 12: that is the same clock twice again. For such a sender
  tests/test_eth_rx.py moves every edge by 8.2 ns.
- **What it does not show.** The tests check the bytes that a program reads and
  sends, not the clock at which the chip sees an edge; one test of the file
  looks at that, in the model. Some tests see few late edges, two cases a single
  one.
- **No run on the RTL.** To the chip a late edge is an edge that came a clock
  later, and the proof in verification/model covers every input.
- **The SPI target's 60 ns stand.** A trial in a copy, which is not in the
  repository, had said that a controller with a clock of its own gets MISO only
  40 ns before the edge that reads it, not the 60 ns of note 6 in
  docs/flexibility-probe.md. Counted again, it had added one clock twice.
  test/test_spi_phase_chip.py moves SCK at 16 places between two clocks, at the
  shortest half period: MISO stands 60 to 80 ns before the edge, and MOSI is
  read less than 40 ns after it.
- **Cost.** About a minute for the Python test, 0.46 ms of simulated time for
  the chip test.

## 12-28-2026 (a host tool names an unknown line, and where it is wrong)

- **mockingbird/identify.py names what is on a line from the bytes of
  programs/capture.s:** a UART with its rate and format, CAN, low-speed USB, a
  remote control, 23 names in all, or "cannot tell". The competition page calls
  such a chip "a useful tool for hardware debugging and reverse engineering";
  this is the host's side of that. Claude wrote it. No program and no word of
  the RTL changed.
- **A wrong name is worse than none.** A reading counts the checks of its
  protocol that came out right, in bits. A name takes 10, and 5 more than any
  other reading of the line has, whether that one has 10 or not. The code that a
  protocol is made of, Manchester under RC-5, is no other reading.
  docs/naming-a-signal.md has the method, every table and every wrong answer.
- **On recordings that nobody here made: 51 wrong names in the one blind run.**
  The first version was frozen before 893 recordings of the sigrok project were
  opened, and the right answers were written down from their notes before the
  run. Of the 2,112 lines that move and that the notes describe, 1,494 were
  right, 476 not named and 51 wrong; on 91 UART lines whose notes give no rate,
  sigrok's own decoder agreed with 90. After repairs made with those recordings
  in view it is 30 wrong. 18 of them are explained by the recording: in 15 it
  holds what the tool says and not what its note says, in 3 the answer is true
  of the part of the line that capture.s can follow. 12 are the tool's.
- **On new lines made by the programs of this repository, and UARTs drawn by
  hand in 15 formats:** of 3,800 lines 3,678 right, 120 not named, 2 wrong, both
  PS/2 data lines of 14,706 bit/s that were printed as 14400. Of 5,000 lines to
  refuse, noise, random bits, wires of buses with a clock and codes it does not
  know, one was named wrongly: noise, called 1-Wire. It is left as found. On a
  seed that no version had been run on, 13: one wrong of 3,800, a PS/2 line
  again, and one of 5,000, a select wire that pulses evenly, called a clock.
- **On the chip.** capture.s on the RTL, popped through the host port, gives the
  bytes that the tests count with. From them the tool names a UART at 921600
  baud, low-speed USB and CAN at 1 Mbit/s, and refuses an 8b10b-like code.
- **Where it ends.** One wire. Lengths to 2 ticks; phases from 5 ticks, 100 ns
  at CLKDIV 1, to 513; the line has to come again; a line with phases shorter
  than a host frame, 196 clocks, comes in pieces. Where two UART formats give
  the same line, 7E2 and 8O1, the answer has both. Samsung, Sanyo and JVC remote
  controls have no check, and a made-up code was called JVC once in the 20,000
  lines to refuse of four seeds. All numbers are for a host as fast as the port
  allows. With 30 us for a byte, 42 of the 3,800 answers are wrong by the same
  rules.
- **Found on the way.** The header of capture.s asks 4.5 ticks of a phase. That
  holds for four in a row, as its test has them; a long row needs 5. And a pulse
  that is missed does not swap low and high, as the header says it does. Both
  are tests now. Note 47 of the probe said the same and is corrected; the header
  is left for a pull request of its own.
- **The review, 12-30, and a fourth version.** A second Claude session that had
  not written the tool reviewed the pull request. What it found, and what was
  done: 7E2 was called 8O1 every time, and other pairs of formats are one line
  too, so the answer names both now. "None wrong" in the first table counted
  three PS/2 lines printed as "UART 14400 baud" as right, because the judge went
  by the measured rate and the answer printed a usual rate within 2.5 %; the
  judge goes by the printed rate now, and a usual rate is printed within 2 %.
  The margin of 5 bits was taken only against readings with 10 bits. This entry
  said 20 names for 23. 15 of 28 one-line faults in the tool passed every test;
  tests/test_identify_names.py has a line made by hand for every name now, and
  all 28 are noticed. The numbers of this entry are those of the fourth version.
  On the 893 recordings every line has the verdict it had.
- **Tests.** 104 new Python tests and 5 new chip tests. 2,795 Python and 126
  chip tests pass, and so do the engine, FIFO, wrapper, long and outside
  benches.
- **Still not checked.** No board: the driver of the Arty wrapper does not run
  capture.s yet. The scripts and the table of right answers for the 893
  recordings are not in the repository; the first version of the tool is, as the
  first commit of the file. Git does not show that it was fixed before the
  recordings were opened: the commits were made afterwards, from saved files.

## 12-28-2026 (PS/2 receivers keep their place when a PC holds the clock)

- **The fault.** After a byte a PC can hold CLK low, so that the keyboard waits:
  the inhibit. If CLK had risen by then, that is one more falling edge.
  programs/ps2_rx.s and programs/ps2_rx_parity.s took it for a start bit and
  lost their place: from a PC that does this after every byte they read only the
  first. Claude found it by playing recordings of real devices, from the sigrok
  project, to the receivers.
- **One more instruction in each.** After the edge that should begin a frame,
  JMP PIN looks at DAT. High is no start bit, and the program waits for the next
  edge. The largest CLKDIVs stay 750 and 583.
- **Two of the recordings are tests now,** in tests/recordings with source,
  license and hash: a keyboard on a PC, and one with a host that only listens.
  Both programs read all 18 bytes of each in the model. On the RTL the chip test
  plays the first key, and Claude played both whole recordings once.
- **After a lost clock edge** neither program came back without a CLR. With the
  instruction they do, at a frame that happens to fit. With typed letters that
  was 16 frames later on average for programs/ps2_rx_parity.s, and in one line
  of six not before the line ended, 24 to 26 frames on. programs/ps2_rx.s checks
  nothing and pushes a wrong byte for every frame until then.
  programs/ps2_rx_parity.s was silent before, and would have pushed three wrong
  bytes on the way.
- **So programs/ps2_rx_parity.s waits after a stop bit of 0,** which is the
  start bit of the next frame, read out of step. Claude added this when it had
  measured the above; I had agreed to the one instruction. On 12-30 I was shown
  the choice, to keep the wait or to take it out, and left it to Claude. It
  stays. The program looks for a start bit again when DAT has been high for 1.2
  ms. Within a byte that is 1 ms at most, ten bits at the slowest clock of IBM's
  book. A lost edge now costs two frames with typed letters, and a wrong byte in
  one line of a hundred. The lines are made up, 1,100 of each kind:
  verification/ps2-lost-edge has the script, its rules and every number, and a
  test holds them.
- **The price.** Four more words: 32, a full page. And after a stop bit of 0
  every frame is lost, good ones too, until DAT has been high for 1.2 ms. The
  protocol allows the next frame 50 us after the last, and every start bit
  begins the 1.2 ms again: a device that sends without such a pause is not read
  until it makes one, or until a CLR. A test has seven good frames 50 us apart
  and 300 us apart, all lost. In the two recordings DAT is high before every
  frame for 1.78 ms or more with a PC and 2.28 ms or more without. That is two
  recordings of keyboards with keys typed by hand, and no promise of the
  protocol. Without the wait the program is 28 words. The wait is sound for a
  CLKDIV of 42 to 181; frames in step are read up to 583 as before. The header
  says what happens outside.
- **Twelve existing tests of PS/2 change.** Six with the instruction: the words
  of programs/ps2_rx.s (two), the looks at DAT (one), noise on DAT, which now
  has to be low at a start bit (one), what a lost and an extra edge do to
  programs/ps2_rx.s (two). None asks for less. Four with the wait: their good
  frame came 20 or 50 us after a stop bit of 0 and now comes 1.2 ms after it,
  which asks for less and is the price above. One asks for more, that an idle
  line brings the program back. The twelfth is the test of programs/ps2_tx.s
  with a receiver on the same wires. It said that the receiver counts the host's
  request as an edge and loses its place; the request is passed over now. It
  names the bytes that are popped where it asked for anything but fa 1c, and has
  a later answer.
- **What stays.** A wrong byte whose parity and stop bit fit; a host cannot tell
  it from a right one. With a PC that holds the clock, its pulse is the eleventh
  edge of a frame that lost one, and one such frame in five is pushed wrong. A
  lost edge of the start bit can do the same for as long as a key repeats. A
  frame that the PC cuts short can still cost the place. So can a byte that the
  PC sends: programs/ps2_tx.s moves DAT one to two ticks after CLK falls, where
  a receiver on the same wires looks for the start bit, and a 1 for bit 0 cost
  the receiver its place at 10 of 25 places of the edge. The host still has to
  CLR the receiver after each byte it sends. Both headers say so and tests show
  it, with the CLR and without.
- **Wrong versions.** 215 versions of the two programs with one change each, 194
  caught, 21 listed with a reason in verification/wrong-programs. Row 9 of the
  probe has these counts now, so the numbers check holds it to them and no
  longer names it as out of date; its test counts 13 such rows for 14.
- **Tests.** 64 new Python tests and two on the chip: 2859 Python and 128 chip
  tests pass, and so do the engine, FIFO, long and outside benches.
- **A review on 12-30 found the texts ahead of the tests.** A second Claude
  session that had not written the change read it once. The first text said that
  a good frame soon after a stop bit of 0 is lost, where it is every frame until
  the line has been idle. The test with programs/ps2_tx.s still gave the reason
  from before the change. And the numbers of what a lost edge costs came from
  runs that were not in the repository. Claude corrected the texts, added a test
  for each and the script with its inputs. No instruction of the two programs
  changed.
- **Still not done.** The header of programs/ps2_tx.s still gives the old reason
  for the CLR, that a receiver on the same wires counts the request as an edge.
  The request is passed over now and the CLR is still needed, for the reason
  under "What stays". That header belongs to a third program and gets a pull
  request of its own. No keyboard has been on the chip's pins.

## 12-28-2026 (two faults that the recordings of real devices showed)

- **i2c_target.s lost its place when SCL pulsed between a STOP and the next
  START.** After a STOP it went on to the next byte and took the pulse for a
  bit, so the next address came out a bit late. UM10204, 3.1.10, note 4, has
  every START reset a device's bus logic. SCL pulses there in 6 of 100 small
  recordings of I2C buses. None of the program's tests had such a pulse.
- **The cure takes no word, and one address.** A STOP now leads to the loop that
  waits for a START, by way of the last word of page 0 and the address check. A
  target set to address 0x01 would pull SDA there after a STOP that ends a write
  to it; after a transfer to another device it is idle and pulls nothing.
  UM10204, table 4, reserves 0x01, and no I2C device may answer it. With the one
  spare word the lost address would be 0x00, the general call, which some
  devices do answer. No way without a lost address: page 1 is full.
- **Its header claimed too much.** It said that the target sees a START or STOP
  at any time while it is not addressed. In the middle of an address byte it
  does not: the bits before and after count as one byte, and the target misses
  the transfer in which that byte ends. Where the byte comes out as its own
  address, it takes wrong bytes, or holds SCL low as in a read for which the
  host has no byte. The program is the same there as before; the header, the
  probe's note 16 and a new test say it now.
- **A third limit, from the review: a STOP right after a START is not seen.**
  With no clock pulse between the two, which UM10204, 3.1.10, note 5, calls a
  void message and an illegal format, the target goes on waiting for SCL to
  fall. A START after it is read as it should be, also with one clock pulse
  before it. Two to eight pulses begin an address byte, and the next transfer is
  missed. The program was the same here before this change. A cure needs a loop
  that watches both lines where one word waits now, and one word is spare, so it
  is stated in the header and held by a test.
- **Qi: all 42 recorded packets are read, where at most 14 were.** The CLKDIV in
  the header of bmc_rx.s, 1500, had been worked out from USB Power Delivery's
  and never met a real Qi receiver. One of the two recorded receivers has the
  second edge of a 1 up to 350 us after the first, not 250, and the program
  looked at the line too early: with 1500 it loses 10 of that receiver's 18
  packets. It is read whole with 1620 to 1730. The other's second edge comes up
  to 304 us after the first; it is read whole with 1490 to 1680 and needed only
  the reader. The CLKDIV is 1650 now, the middle of what reads both.
- **The host's reader for Qi changed too.** Where a preamble's first edge is the
  middle of a bit, the start bit of a packet's first byte goes missing: in 15 of
  24 packets of one recording and in 9 of 18 of the other. qi_read() in
  mockingbird/bmc.py now does without it. So one wrong bit, that start bit read
  as a 1, no longer makes it refuse a packet. Every other wrong bit from the
  header on still does.
- **The reader looks for a header without a start bit only where the preamble
  ends.** The review of this change found that it looked at every one of the
  preamble. Ten ones are a byte 0xFF with its parity and stop bit, so a right
  packet with a preamble of 14 ones or more, a header of 0xFC to 0xFF and a
  checksum byte of 0xFF came back as a header 0xFF with 27 wrong bytes. A header
  can begin with seven ones at most before a 0, so the reader now looks at the 0
  that ends the ones and up to seven bits before it. The price: a packet with
  the header 0xFF whose start bit is missing is not read. One case is left that
  no reader can help: a 0 by a wrong bit in the preamble, with four ones before
  it and ten behind, is a start bit and a header 0xFF, and with that checksum
  the packet behind it is right in every bit the code checks. Two tests hold all
  of this.
- **Three more recordings are tests:** the AD5258 and both Qi receivers, 70 kB.
  They fail on the old programs.
- **One-fault versions.** Of 282 of i2c_target.s 220 are caught, and the other
  62 are listed with a reason in verification/wrong-programs/passes. New tests
  hold what an older run of them had left open: a count of three pads for two,
  and the header's times for SDA. Of 140 of bmc_rx.s 134 are caught, one of
  them only by a recorded Qi receiver, and 6 listed.
- **The I2C target that a second session wrote blind sees a START or STOP in
  every bit, and nothing of it goes into this program.** It is
  verification/two-writers/i2c_target/second.s. Its way is its whole structure:
  SDA is watched while SCL is high, the CRC register counts the bits, and SCL is
  held low at every ACK. Played into five of the six recorded buses, both
  programs give every byte right; the sixth has a device at an odd address,
  which the second program cannot be set to as it is written. But at 400 kHz,
  where SCL is low for 1.24 to 1.26 us, the second one still holds SCL at 71 of
  the recorded rises, so those controllers would have had to wait at every byte.
  This one holds for 0.72 us at most and at none. The second one is a program
  for a bus whose controller waits; this one keeps its two limits, stated and
  held by tests.
- **What else the review corrected.** The header of bmc_rx.s, note 54 and the
  message of the commit that changed the CLKDIV said that both recorded
  receivers need the later look; it is one, and the commit message stays as it
  is. The header of i2c_target.s, note 16 and a test's name said that address
  0x01 would answer every STOP. And row 1 of the table in
  verification/two-writers/README.md still quoted the old header.
- **Checks that follow.** The new test with the clock pulses joins the I2C
  target's row in tests/test_late_edges.py and passes under 20 coins. The
  comparison of verification/two-writers passes unchanged. Row 16 of the probe
  has the count of versions that run.py makes, so it leaves the list of stale
  sentences in verification/numbers/check.py, and tests/test_numbers.py counts
  12 of them.

## 12-30-2026 (three more kinds of test for the PS/2 receivers)

- **Why.** A review from outside of the change of 12-28, which I had pasted in,
  asked for tests with a clock edge lost at different places, with a wrong stop
  bit and no lost edge, and with frames close together. Claude wrote them. No
  program changes.
- **A recording with one edge taken out.** In each of the two recordings each of
  the 198 clock edges of the keyboard is taken out in turn, and both receivers
  read the rest. The test counts for each place how many frames are lost and how
  many wrong bytes are pushed, and holds the programs to those counts. They are
  what the programs do today, not what they should do. Without a PC
  programs/ps2_rx_parity.s pushes nothing wrong at 196 places and loses that
  frame and, where there is one, the next; at two it pushes one wrong byte. With
  a PC it pushes a wrong byte at 34 places. programs/ps2_rx.s without a PC never
  gets back.
- **A PC's pull does not always put them in step.** A program that sees the pull
  counts it as the eleventh edge. In the recording CLK is high for 0.67 to 0.79
  us before the pull, less than a tick of 1 us, and after five of the 18 frames
  the programs do not see it: the next frame is lost too. That, and a lost start
  bit of a byte that begins with a 1, are 55 of the 198 places. With ticks of
  0.5 us the seven places of the second kind are left. The test holds both.
- **On the chip.** A lost edge at each of the eleven places of a frame, each in
  a run of its own, with the byte 55: programs/ps2_rx.s reads it differently at
  each place but the last two, and what both programs pop is pinned for each
  place. At the start bit's place programs/ps2_rx_parity.s pushes a wrong byte,
  as at two places of the recording. And a stop bit of 0 with no edge lost,
  frames at the least gap after it and one after half the wait. Both on two
  engines with both receivers, the model equal on every clock.
- **The review.** The first form of the chip test passed whichever edge was left
  out, and the test's text said that the PC's pull always puts the programs in
  step. Both are repaired as above.
- **Tests.** 4 new Python tests and two on the chip: 2,918 Python, 63 engine and
  FIFO, 130 chip and 89 long tests pass, and so do the benches against outside
  models. The lists of wrong versions of both receivers are as they were.
- **Still not checked.** The lost edges are ones that Claude took out, not ones
  that a device lost. No keyboard or mouse has been on the pins.

## 12-30-2026 (rules for a second reviewer from another company)

- **AGENTS.md, written by Claude.** Codex, OpenAI's coding agent, reads this
  file before it reviews a pull request. What one session of Claude writes,
  another session of Claude reviews, and both can miss the same thing. I want a
  reader from another company beside that.
- **What it says.** The reviewer reads and never edits, and only I change src/,
  fpga/ and info.yaml. The assembly is this project's own and is defined only in
  docs/isa-v1.md and docs/isa-v0.md; without that a reader would take it for
  RP2040 PIO. A finding needs the line, the sentence of the specification it
  breaks and an input that fails.
- **Three rules, each with what is not a fault.** A program does what its
  protocol's own specification says, except for limits that its header or the
  probe states. A test, new or changed, catches a wrong program and wrong RTL.
  The ISA documents lose no promise by accident, and the RTL does what they say,
  as long as the host keeps their rules.
- **The review.** Another session of Claude found that the first form asked
  nothing about new tests or about a change to the ISA documents. Both are in
  now.
- **It is no check.** No job depends on it, and a pull request without a finding
  from it is not proved by that. It is also no outside reader for fpga/arty.xdc
  and fpga/build.tcl, whose lines came from ChatGPT.
- **Tests.** Nothing that a test reads changes. All suites pass as before: 2,918
  Python, 63 engine and FIFO, 130 chip and 89 long tests, and the benches
  against outside models.
- **Still open.** When this was written, no review had run with these rules. The
  first ones will show how many findings are real, and whether the rules have to
  change.

## 12-28-2026 (the chip on an Arty A7-100T: wrapper, serial bridge, bench)

- **The chip runs inside a wrapper for a Digilent Arty A7-100T, and nothing
  under src/ changes.** fpga/arty_top.v gives it a 50 MHz clock, a reset and a
  host, and wires its 24 pins to the board's Pmod connectors, flash, Ethernet
  PHY and USB serial port. I wrote it from docs/arty-brief.md, which Claude
  wrote, after ChatGPT had given me an outline in words. fpga/arty.xdc and
  fpga/build.tcl are lines that ChatGPT showed me and I typed in. docs/ai-use.md
  says how. No board has run yet.
- **The first host is the PC.** A bridge in the wrapper turns bytes from the
  board's USB serial port into frames on the host port, at 1,000,000 baud, and a
  break on that line resets the chip and the bridge. So the board needs nothing
  but its USB cable. With sw[3] up a host on Pmod JB takes the bridge's place.
  The contract is the brief's: Claude proposed it and I took it.
- **The clock is CLK100MHZ halved by one flip-flop, through a BUFG.** The
  wrapper has one clock, so an MMCM buys nothing, and the bench could not
  simulate one. fpga/build.tcl stops when the 50 MHz clock is missing after
  synthesis.
- **Where the brief leaves room, the wrapper has these numbers.** A break is the
  line low for 5,000 clocks, where more than 500 and at most 50,000 are asked.
  SCK is high for 8 clocks and low for 8, with 8 between CS and the edges at
  both ends, where the port needs 4. rst_n stays low for 64 to 67 clocks,
  depending on what caused the reset, where 64 are asked. A reply starts 366
  clocks after its command, where 1,000 are allowed.
- **Two changes after the review.** sw[3] now passes two flip-flops before it
  reaches the reset and the break, and the four synchronizers carry ASYNC_REG,
  so that Vivado keeps each pair together. Both were remarks of Claude's review,
  and the lines are mine. The other switches pass no flip-flop, and sw[3] still
  chooses the host's pins directly: a switch that is moved in mid-run can cut a
  frame or a byte.
- **The bench is the real chip inside my wrapper, with Claude's driver at the
  serial port.** make UNIT=arty, by Claude: 31 tests, 28.40 ms simulated. Eleven
  of the brief's twelve requirements have tests by name, and the first, the
  ports, is checked by reading. A frame of every kind gets the reply that the
  Python model gives, and a watch holds the eight rules of the host port in all
  31 tests. The flash and the PHY in the bench are Claude's models, not their
  makers'. The driver, mockingbird/host.py with board.py and flash.py, has 61
  tests of its own against a model of the bridge.
- **44 broken versions of my wrapper, one change each: 40 fail, and each message
  names its fault.** The four that pass are no holes: a synchronizer with one
  flip-flop less, twice, which simulation cannot see, a receiver bit of 49
  clocks, and a pause of 1 clock after a frame. The brief still holds with the
  last two. One version found a hole in the bench: two status bits swapped in a
  reply passed, because no reply had RX_FULL or RX_OVF set. The test now sends
  83 commands, and a program fills its RX FIFO until both are set.
- **What the bridge does not do.** From a PC that is 0.5 % fast, 177 commands in
  a row get their replies, where the brief asks for 64; after that a reply is
  lost without a sign. A line that is low for 700 to 2,500 clocks is no break
  and leaves one byte in the bridge until a break or a reset. With sw[3] up the
  bridge still answers the PC. No test sees the LEDs.
- **The pins.** All 47 pins of fpga/arty.xdc agree with the brief and with
  Vivado's I/O report, and 46 with Digilent's Arty-A7-100-Master.xdc, checked by
  script. The 47th is L16, the flash's clock, which Digilent's file does not
  have: it is from the LiteX project's board file and a thread in Digilent's
  forum.
- **Vivado 2026.2 routes it and writes a bitstream.** 2,466 of 63,400 lookup
  tables (3.89 %), 88 of them as distributed RAM, 2,015 flip-flops, no latch, no
  block RAM, no MMCM. All 5,385 endpoints meet their timing. On the 50 MHz
  clock, at 20 ns, the worst setup slack is 9.880 ns, on a path inside the chip,
  and the worst hold slack is 0.024 ns. The smallest setup slack of the design
  is 8.027 ns, on the one path from the 50 MHz clock to the 100 MHz clock, the
  divider's own flip-flop, which has 10 ns. Its hold slack is 0.284 ns. No DRC
  message, no error, no critical warning. Of the 10 warnings four are about
  src/engine.v: Vivado takes its constant PULL for an I/O property and ignores
  it, which changes nothing in the build.
- **Totals.** With the wrapper in the tree 115 suites pass, none fails and none
  is skipped: 2069 Python, 26 engine, 6 FIFO and 114 chip tests, the long runs,
  the benches against outside models, and the 31 on the wrapper.
- **Still not checked.** No board has run: that is the next branch. The bench is
  RTL simulation with ideal pins: no delay, no metastability, no bounce, and a
  wire where the board has a BUFG. fpga/arty.xdc gives the pins no timing, as
  the brief says, so Vivado times nothing at the pins, and its figures are for
  this FPGA and not for the ASIC. Hold is met by 0.024 ns in Vivado's model and
  no more. Only the board can confirm L16. The FPGA's pull-ups are weak.

## 12-29-2026 (program memory in four macros, far jump, 32-bit CRC)

- **The freeze is opened a second time, for the program memory.** Each engine
  gets one of IHP's memory macros, RM_IHPSG13_1P_256x16_c2_bm_bist, in place of
  64 words in flip-flops. With it come a far jump and a CRC of 32 bits. It
  closes again when this branch is merged. Main keeps the chip of the tag
  chip-v1 until then.
- **Why.** The four flip-flop memories take about 486,000 um2, two fifths of
  the core, for 64 words each. One macro is 28,127 um2 and holds 256. The
  competition page says that SRAM can be more area-efficient for instruction
  memory and allows IHP's macros. Programs that did not fit can now be
  written: a CAN or USB sender with its CRC inside needs about 70 words.
- **Nothing moves in time.** The macro reads at a clock edge, a clock later
  than flip-flops read. So the engine gives the address one clock ahead, as a
  new output, fetch: the value pc has after the coming edge. Every instruction
  executes in the clock it did before, and a host and a program written for 64
  words work unchanged. The full text is in four new sections at the end of
  docs/isa-v1.md.
- **256 words, eight pages.** PC, START and PTR are 8 bits. JMP stays in its
  page of 32 words. JMPF, opcode 10, reaches every word. It has the eight
  conditions of JMP and no delay, because the condition takes the delay's bits.
- **The last word.** The upper byte of START is LAST: word 0 follows word LAST.
  A 0 there means 63, so a host of today gets today's wrap. Five shipped
  programs fill 64 words and run on into word 0, and they must not change.
- **CRC of 32 bits.** The register and the polynomial are 32 bits wide. The
  upper half of the polynomial is POLYH, register 0 of a second bank of config
  registers behind host command 6. A write to POLY clears it, so a host that
  knows only POLY still gets a CRC of 16 bits or less. CRC SWAP changes the two
  halves, for reading the upper one. The Ethernet check sequence is the test.
- **Room is left for what may follow.** Opcodes 11 and 12, registers 1 and 2 of
  the second bank and one argument bit of the CRC step stay free for a
  full-speed USB line unit and CAN FD, which are still trials.
- **The ID byte is 0x6D,** where it was 0x4D, so that a host can tell this chip
  and its Arty build from the one before.
- **What a trial showed, on Claude's design and not on mine.** A layout of a
  stand-in with these three changes: 34.7 % fill where main has 64.1, 5.80 ns of
  slack at the slow corner at 20 ns, precheck 10 of 10, no routing violation,
  LVS clean. My RTL has to show its own figures in the hardening run.
- **Four checks of the flow are switched off,** each with its reason beside it
  in src/config.json. Three have one cause: the macro's view blocks strips of
  Metal4 that are empty in its layout, and the power stripes cross them on
  purpose. One of the four is the power report that the competition page tells
  entrants with macros to read. verification/layout makes that check on the
  finished layout after every hardening run, and counts in addition that every
  supply pin of every macro lies under a wire of its net.
- **The risk.** No chip has carried this macro yet. Tiny Tapeout says so in its
  example, whose settings and four files this branch uses. If the macros fail,
  no engine runs. A second piece follows for that: a way to read the memories
  back, and 64 flip-flop words that engine 0 can fall back on.
- **Tests before the RTL.** Spec, model, assembler and tests are on the branch
  first. On main's RTL all 54 engine tests fail and so do the new chip tests
  that need more than 64 words. All 61 shipped programs assemble to the same
  words as before.
- **The random chip test has a new fixed seed,** 23 in place of 12, new minimum
  counts and a default run of 199,000 clocks where it had 149,000: one engine
  in four gets all 256 words, and loading them takes time. The gate-level
  job's run of it grows by a third.
- **Still not checked.** Everything about my own RTL: it is not written as this
  entry goes in. The proofs are for the flip-flop memory and fail on this
  branch until they are redone. No simulation here shows a macro that fails.

## 12-30-2026 (reading the memory back, engine 0 without its macro)

- **Two additions against a macro that does not work,** on the branch of the
  memory change, before it is merged. No chip has carried this macro yet, and
  without them a chip whose macros fail runs nothing and cannot say so. I said
  yes to both on 12-28 and chose the size of the copy on 12-29.
- **Read-back.** Host command 5, PEEK, reads a stopped engine's macro at PTR
  into one 16-bit register for the chip, and PTR steps as for a PROG. Every
  frame with command 5 returns that register in place of status and rx_head,
  so N words take N + 1 frames. A PEEK to a running engine reads nothing. A
  host can now compare what it loaded with what the macro holds.
- **Fallback.** Engine 0 keeps its words 0 to 31, the first page, a second
  time in flip-flops, written by the same PROG frames. With FALLBACK set, bit
  0 of register 7 of engine 0's second config bank, it executes that copy at
  PC bits 4:0 and uses nothing of its macro. The bit is taken only while
  engine 0 is stopped. PEEK reads the macro in fallback too. The assembler
  has no word for it: it is the host's decision after a read-back.
- **Why 32 words and not 64.** Claude's layout trial laid out both. A copy of
  64 words left no room to route the 8 KB frame memory that may come later;
  with 32 words it routed. 55 of the 61 programs fit in 32 words. The six
  that do not are can_tx, usb_tx, i2c_target, swd, dali_query and eth_tx.
- **What it buys, and what not.** One engine with one page if its macro gives
  wrong words. Not the other three engines, not a program above 32 words,
  and not a macro that fails electrically: no simulation here shows that.
- **What it costs, on Claude's trial design and not on mine.** Fill is 39.4 %
  where the memory change alone had 34.7. Slack at the slow corner is 3.56 ns
  at 20 ns where it was 5.80, and 0.23 ns at 16.67 ns where it was 2.47: the
  choice of one word in 32 is now the longest path. My own layout of the
  memory change alone, on 12-29, has 34.4 %, 5.60 ns and 2.27 ns.
- **The ID byte stays 0x6D.** One chip change, one new byte.
- **Tests before the RTL.** 75 tests of the model, 14 chip tests that use the
  pins alone, and a build of the chip with dead memories in the macros'
  place: random words in one test, x in another. On the RTL of the memory
  change alone 11 of the 14 fail, 2 of the 3 tests with dead memories, and
  the random chip test and the Arty bench each at a PEEK frame.
- **Checks that changed.** The promise test for reserved host commands no
  longer sends command 5 and sends the still ignored registers of the second
  bank instead. The random chip test has PEEK and FALLBACK in its traffic,
  a new fixed seed, 9 in place of 23, because the new frames shift every
  draw, and new minimum counts. The Arty bench sends five PEEK frames and its
  simulated bridge answers them.
- **Still not checked.** My RTL of this part: it is not written as this entry
  goes in. The dead memories are tested on the RTL only, not at gate level.
  The proofs know neither the memory change nor these two additions yet.

## 12-30-2026 (the tests from the spec alone, on the chip with 256 words)

- **The 81 tests of 12-28 are the tests of the chip before this one.** Each
  checks the ID byte, so here all 81 fail as they stand. With only the ID
  changed, 73 pass: none of those that hold pins, clock edges, FIFOs, links or
  the host port had to change, which is what "Nothing moves in time" promises.
- **Of the 8 that fail, 7 hold a sentence that this change rewrote:** PTR wraps
  at 256, bits 15:8 of START are LAST, opcode 10 is JMPF, a CRC load with bit 1
  set is SWAP, and their second model had the old memory.
- **The eighth was right.** docs/info.md still printed `4D 10 00` and
  `4D 1C 00` as the replies of its example, and spoke of a 6-bit program
  counter, a 16-bit CRC and a delay field in every instruction. The page is
  corrected.
- **Three more passed although their sentence had changed** (host commands 5 to
  7, jumps and pages, START). Claude rewrote these 10 and wrote 6 new tests:
  the last word, the far jump, a word loaded where PC stands, PROG frames to
  a running engine, a CRC of 32 bits against its published values. They have
  30 more rows in docs/promises.md.
- **All 87 passed on the RTL of this branch's first push (9f5ae62), the
  rewritten and new ones at their first run.** They were written from
  docs/isa-v1.md and tried on the second model first. Claude did not open
  src/, mockingbird/ or the other tests of this branch for them.
- **Not what the tests of 12-28 were.** By now the session had read the RTL of
  the chip before, so this is the reading of someone who knows the
  predecessor's RTL. The files as frozen stay in the history of main as the
  tests of chip-v1. tests/test_spec_only_frozen.py holds the new hashes.
- **Read-back and the fallback got tests before their RTL existed.** From
  the two sections of docs/isa-v1.md alone Claude wrote
  test/test_spec_only_readback.py, 12 tests for 22 new rows (Q and Z), put
  both into the second model, and froze the files with their sha256. No
  chip had run them: they passed on the second model, and noticed each of
  50 places in which that model was then broken, one at a time. Claude had
  not opened the stand-in chip, the tests or the brief that came with that
  change; it had seen short notes with the design in outline. The 87 tests
  send no whole frame of host command 5 and never write FALLBACK.
- **Two sentences of those sections are unclear,** and the tests take a
  reading: what a write to FALLBACK leaves alone in a stopped engine, and
  "a word loaded where PC stands" above the first page (docs/promises.md,
  readings 16 and 17).
- **Still not checked.** What the entry of 12-28 lists, and three sentences
  of the two sections that no pin can show.

## 12-30-2026 (layout: buffers in long wires, for the pins of the memory macros)

- **One setting added to src/config.json:** DESIGN_REPAIR_MAX_WIRE_LENGTH
  200. The flow's design repair after placement then puts a buffer into
  every wire longer than 200 um. The default is 0, which adds none.
- **Why.** My hardening run of the memory change on 12-29 passed, with
  warnings at the slow corner: 18 pins over their slew limit, 8 of them
  inputs of the memory macros (0.72 to 0.80 ns against 0.595), and 6
  outputs of the macros with more load than their timing table goes to (up
  to 0.107 pF against 0.064). Beyond the table the macro's delay is a
  guess of the tool, so the timing report is worth less there.
- **Where the number comes from.** Claude laid out a scratch chip of its
  own with read-back and the fallback, one layout for each setting it
  tried. With this one no slew and no load warning was left at any of the
  three corners, where the same chip without it had 8 and 12. Fill went
  from 38.98 % to 40.29 %. Slack at the slow corner was 5.22 ns at 20 ns
  and 1.89 ns at 16.67 ns, where it was 5.18 and 1.85 without. Hold was
  met with 0.61 ns, LVS was clean, and Tiny Tapeout's precheck passed 10
  of 10. A design repair after routing and wider repair margins changed
  nothing and are not in.
- **The same line on the memory change as I pushed it** (9f5ae62: the RTL
  and the settings of 12-29, plus the line), again a layout by Claude: no
  slew and no load warning at any corner, where my run on GitHub had 18
  and 6. Fill 35.48 %, where it was 34.4. Slack at the slow corner 6.13 ns
  at 20 ns and 2.80 ns at 16.67 ns, where my run had 5.60 and 2.27; two
  layouts of one chip differ by about 0.25 ns, so that is no gain to count
  on. Hold met with 0.62 ns, routing and LVS clean, no antenna violation.
- **Not checked.** A layout of the RTL of this branch as it is now, with
  read-back and the fallback, and the setting: the hardening run of the
  push is the first. The three counts and the
  macros' pins are read in its final timing report.

## 12-30-2026 (the proofs on the chip with memory macros)

- **The proofs are redone on my RTL of the memory change** (977b68f, with
  read-back and the fallback): the four formal proofs, the proof that the
  model and the RTL are the same machine, and the proof of the netlist. The
  formal job was red on this branch because they still described the chip
  with flip-flop memory. Claude changed nothing in src/. The entry after
  this one was written before them and lists them as owed.
- **Each proof had to say what a macro is,** because src/ only declares it.
  The chip proof leaves its output free, any 16 bits in every clock, and
  states what the chip does at its pins: a macro is written only by a PROG
  frame to a stopped engine, at PTR; in every other clock it reads at the PC
  of the next clock, or at PTR for a PEEK; it is never written while its
  engine runs. The model proof takes IHP's simulation model, proves that it
  is a memory of 256 words with one port, and follows a program word from
  the frame to the instruction. The netlist proof takes the macros out of
  both sides and proves that each of their pins gets the same value.
- **Two statements for the additions of 12-30, proven for every content of
  the chip.** A PEEK to a running engine changes nothing: no register and
  no input of an engine, a FIFO or a macro differs from a clock without a
  command. With FALLBACK set, what engine 0's macro puts out reaches the
  read-back register after a PEEK of engine 0 and nothing else. From
  there it reaches the reply of a PEEK frame and MISO, and no more: two
  further statements say so, the second added after the review.
- **The engine and host port proofs follow the spec as it is now:** a PC of
  8 bits, the last word, the far jump, a CRC of 32 bits, the address the
  engine gives its memory, and the reply of a PEEK frame.
- **No fault in the RTL.** The proofs also confirm one sentence of the
  spec that is easy to miss: a PROG frame whose command comes in a reset
  clock still writes its word ("Program memory is not reset"). The chip
  before did the same.
- **Are the proofs awake.** Broken designs: 87 of 87 engines, 63 of 63
  chips and 25 of 25 host ports are caught, and the 4 edits that change
  nothing pass. The model proof notices 126 of 126 faults planted in the
  model and all 167 in the RTL. The engine proof passes with the second
  proof engine too.
- **Two holes in the model proof, both closed.** The program that changes
  one register at a time, in every kind of clock, found them: no part said
  that the host port is given the read-back register, and none could have
  seen a CLR write engine 0's copy. Now 1,173 such changes are noticed and
  70 are listed as harmless, each with its reason.
- **The netlist proof passes on a scratch netlist,** which Claude's layout
  session made of 977b68f with the same flow: 2,459 flip-flops. All 68
  faults planted in that netlist are noticed, 16 of them at the macros'
  pins. Its first run failed, and not for a difference: eight flip-flops
  of LAST have another name in the netlist, and the proof paired six of
  them with the wrong registers. It now tries random contents until one
  register is left.
- **Checks that changed.** Statements of the engine, chip and host port
  proofs, their lists of broken designs, the parts and fault lists of the
  model proof, and how the netlist proof pairs flip-flops. All for the
  chip as docs/isa-v1.md describes it on this branch. And one job: the
  scope check compared every pull request with main, so on a pull request
  of Claude's into this branch it reported my own RTL commits. It now
  compares with the branch the pull request goes into. Nothing changes
  for a pull request into main.
- **On GitHub, after the push of the proofs.** The netlist job proved the
  netlist of my hardening run of 977b68f, which Claude's session cannot
  fetch: the same 2,459 flip-flops and the same gate counts as the scratch
  netlist. The changed proof passed again on the netlist of 576908e, which
  has no macro. The formal job passed, and all 146 suites.
- **Still not checked.** That a macro on the chip does what IHP's model
  says. The wrong edits on this RTL.

## 12-30-2026 (the header of the PS/2 sender, on a receiver on the same wires)

- **programs/ps2_tx.s, the header only.** It said that a receiver on the same
  wires counts the request as a clock edge and loses its place. Since 12-28 the
  receivers pass over an edge with DAT high, so that is over. The header now
  says what they do. Both read the byte that is sent as a frame.
  programs/ps2_rx.s pushes it, or at some alignments a wrong byte in its place.
  programs/ps2_rx_parity.s drops it at the acknowledge, a 0 where the stop bit
  is, and then waits for an idle line, so an answer that begins within 1.2 ms
  after the acknowledge is lost. Either can still lose its place, because the
  sender moves DAT where a receiver looks for the start bit. The advice holds:
  CLR the receiver after each byte sent. The tests for this came with the
  receivers' change. This closes the item left open on 12-28.
- **Two more lines there.** The header said that each bit comes one to two ticks
  after the falling edge. The parity bit takes two to three, because one more
  instruction stands between the edge and the bit. The test of the wires allows
  for it: at CLKDIV 50 DAT moves 52 to 151 clocks after an edge. And the first
  bit, with a device that starts to clock 100 us after the request, comes one to
  two ticks after its edge only up to CLKDIV 312: over that the edge is there
  before the program looks for it, and the bit comes up to 4.2 ticks after it at
  361, still in time. That is as old as the program; a new test holds it. No
  instruction changes.
- **Wrong versions.** The program has its list now: 141 versions with one change
  each, 113 caught, 28 listed with a reason. One of them was a hole and is
  closed. With a PUSH that does not wait, the seventeenth result is lost when
  the host pops nothing, and no test left the results in the FIFO. A new test
  does.
- **One existing test changes in its text only.** The sentence that said the
  header still had the old reason goes, there and in note 10 of the probe.
- **The review** found no fault in the program or its tests. It found that this
  entry and the probe had one of the listed versions wrong, and the two limits
  of the header that the lines above name: the first bit over CLKDIV 312, and
  the wrong byte from programs/ps2_rx.s.
- **Tests.** 2 new Python tests: 3,244 Python, 95 unit, 152 chip and 107 long
  tests pass, and so do the benches against outside models.
- **Still not checked.** Five of the 28 listed versions put a bit a tick later
  than the header says: four of them only over CLKDIV 300, and one, the stop bit
  after a parity bit of 0, at every CLKDIV. No test measures that. The sender
  and a receiver together run in the model only. No keyboard or mouse has been
  on the pins.

## 12-31-2026 (the wrong edits on the chip with memory macros)

- **The wrong edits ran again on the RTL that is on main** (4165e21), because
  the memory change moved or changed a good part of it. 2,724 small edits,
  377 more than on 12-28. Of the 2,649 made by rule, 201 do not compile and
  a test catches 2,179. 153 are proven to be the same circuit and 104 to make
  no difference that a host can see. 12 are left. The 75 aimed edits are all
  caught.
- **No fault in the RTL, one gap in the tests.** The memory macro's pin A_DLY
  has to be 1. With 0, IHP's model writes an error into the log and the
  simulation goes on, so every suite passed. The proof that the model and the
  RTL are the same machine rejects it. The bench with dead macros has a test
  for the pin now.
- **One more test, for the gate level.** Three edits to the rule that LAST 0
  means 63 were caught only by suites that do not run there. A new test in
  test_sram_chip.py catches all three.
- **The 12 that are left** are in verification/wrong-edits/README.md with a
  reason and with what stops each: a proof fails on 8 and synthesis refuses 4.
  Five came with the memory change. In two of them a stopped engine's macro
  reads at PTR when it need not, and nothing looks at that word.
- **The review found a weakness in both proofs:** a read past the end of an
  array is undefined in Verilog, but Yosys reads another word. Both refuse a
  chip now that can do that. No result changed, and src/ itself cannot.
- **They run on GitHub now,** started by hand (wrong-edits.yaml), because one
  run takes 56 hours of simulation. It is no check of a pull request. These
  runs came from a scratch branch that is not merged: GitHub starts a workflow
  by hand only when it is on main.
- **Still not covered.** The timed WAIT is not on main yet, so no edit touches
  it. The list and the run have to be made again when it is.

## 12-31-2026 (host driver: the second config bank, the reply of a PEEK)

- **The first findings of the second reviewer.** Codex read pull request 46, the
  memory change, at bb1b16f and reported two faults. Claude compared both with
  docs/isa-v1.md and ran them against the model of the bridge: both are real,
  and both are in mockingbird/host.py, the driver for a PC, which that pull
  request did not change. Neither is in src/ or in the specification. I merged
  46 as it was, and this is the repair.
- **load() wrote the first bank alone.** The assembler keeps `.cfg POLYH` in a
  list of its own, for host command 6, and the driver never sent it. A program
  with POLY 0x8320 and POLYH 0xEDB8 had the polynomial 0x00008320 on the chip,
  where the model has 0xEDB88320. Now the second bank is written after the
  first, because a write to POLY clears POLYH. cfg() takes POLYH by its name
  too, where it raised an error. No program in programs/ sets POLYH yet.
- **A word read back was taken for a status byte.** The reply of a PEEK frame
  carries the read-back register in place of status and rx_head. The driver read
  its upper byte as status all the same, so the word 0x1000 looked like
  TX_EMPTY, and the driver counted 16 free places in a TX FIFO that was full.
  After RUN without CLR it then sent 16 pushes at once, and a refused byte ended
  up behind a later one. The driver has no call for PEEK, so this needed a frame
  sent with xfer(). Now no room is counted from such a reply. The reviewer named
  a line of src/host_port.v for it; that line does what the specification says.
- **Tests.** Four new ones in tests/test_host.py, against the model of the
  bridge: one for each fault, one for cfg(), and one that only the reply of a
  PEEK is left out of the count. The first two fail on the driver as it was.
  Fourteen wrong versions of the repaired driver, each with one change, all fail
  one of the four.
- **The review.** Another session of Claude read the pull request against the
  specification. It found that this entry said too much about the brief, and
  that the tests let two careful wrong drivers pass: one that counts no room
  after any PEEK, and one that ignores the status of a CFG2 frame as well.
  Before that, the first nine wrong versions had shown a third: every reply
  behind a PEEK in the same batch ignored. All three fail now.
- **Docs.** docs/host-driver.md describes this chip now. docs/arty-brief.md has
  the new ID, 0x6D, in its examples and nothing more. Its paragraphs on the
  program memories, on what Vivado builds them from and on the files of src/ are
  still those of the chip with its memory in flip-flops. They stay owed, with
  the entry of 12-30 on the second push.
- **Checks that changed.** mockingbird/host.py, which the tests of the driver
  and the Arty bench use, and one line of comment in mockingbird/board.py. No
  test that was there changed.
- **Totals.** All 146 suites pass: 3,642 tests passed, none failed, 14 skipped,
  on main with pull requests 53 and 58 in it.
- **Still not there.** Calls of the driver that read the memory back and set
  FALLBACK: the benches in test/ have them, the driver has not.

## 12-30-2026 (a third PS/2 receiver, which times the clock)

- **Why.** programs/ps2_rx_parity.s counts the clock edges of a frame. After a
  lost edge it finds its place again only at an idle line of 1.2 ms, and with a
  PC, whose pull on CLK is one more edge, it can push a wrong byte. A review
  from outside that I had pasted in asked whether a recovery by the clock should
  be looked into. Claude tried it and wrote programs/ps2_rx_timeout.s. I had not
  asked for a third receiver, so it came as a pull request of its own.
- **What it does.** It checks the parity bit and the stop bit as
  programs/ps2_rx_parity.s does, and it looks at CLK every 2 ticks while it
  waits for an edge of a frame. CLK high for more than 72 ticks is a lost edge:
  the protocol's longest high time is 50 us, and a lost edge leaves 90 us or
  more. CLK low for more than 78 ticks after one of the first ten edges is the
  host, which stops the device: the frame is dropped and the one that the device
  sends again is read. After every fault it waits until CLK has been high for 86
  ticks. 32 words, one page. The parity goes through the CRC register, which is
  one bit with POLY 1, because JMP PIN has to look at CLK.
- **What that buys.** In each of the two recordings of keyboards each of the 198
  clock edges was taken out in turn. The program loses the frame without the
  edge and no other, at all 198 places of each, and pushes nothing wrong.
- **What it costs.** After a fault, frames with CLK high for less than 86 us
  between them are lost until a longer pause. The protocol allows 50 us; the
  recordings have 1.08 ms or more. Below 72 us a wrong byte can be pushed. After
  a lost start bit or a lost stop-bit edge the next frame needs CLK high for 160
  us. A host that stops the device while CLK is high before the eleventh edge is
  not seen as one, since the program does not time CLK low after that edge: the
  byte is pushed twice, or not at all when a parity bit of 0 is still on DAT.
  And CLKDIV has to be 36 to 62, where programs/ps2_rx_parity.s reads frames up
  to 583. The header says all of this, and seven tests named test_shortfall_
  state it.
- **Three other forms were tried first,** in scratch. One went straight back to
  the start bit after a fault: with frames close together it pushed a wrong byte
  in half of the lines. One without the look at DAT at the start bit pushed
  wrong bytes with a PC. So the wait and that look are in.
- **The tool for wrong versions learns the CRC instruction.**
  verification/wrong-programs/run.py could not read a program with one. The
  rules for the other instructions are as they were, and no other program with a
  list has a CRC instruction. Of this program: 155 versions with one change
  each, 147 caught, 8 listed with a reason. The first run left 22, and four of
  those showed holes that tests now close: a frame with the wrong parity bit and
  a stop bit of 0 at once, an input beside DAT that is high, and the idle line,
  which was pinned a tick too loosely.
- **The one review** found no instruction to change and three statements that
  were not true: that a host that stops the device always has its frame dropped,
  that only a lost start bit needs the longer pause, and that the limit for CLK
  low was pinned by a test. Claude measured each, and the reviewer was right.
  The header, the probe and this entry now say what the program does, and three
  tests were added: CLK low for 75 and for 79 ticks after each of the first ten
  edges, and the two shortfalls. The tool for wrong versions also refuses a CRC
  SWAP and a POLY written in hex now, where it stopped without a reason or made
  no version; no program has either.
- **Tests.** 91 new Python tests and three on the chip: 3,339 Python, 96 unit,
  156 chip and 107 long tests pass, and so do the benches against outside
  models.
- **Still not checked.** No keyboard or mouse has been on the pins. The lost
  edges are ones that Claude took out, not ones that a device lost. The program
  has not run on the same wires as programs/ps2_tx.s: its header's advice, to
  CLR it after each byte sent, comes from the other two receivers.
  programs/ps2_rx_parity.s is as it was.

## 12-28-2026 (capture.s: what its header said of short phases was wrong)

- **Two sentences in the header of programs/capture.s were wrong:** that a phase
  has to last 4.5 ticks, and that when a shorter one is missed "low and high are
  swapped". Claude had written the header on 12-27 and found it on 12-28, while
  the tool that names a line was tried on rows of short phases. Note 47 of
  docs/flexibility-probe.md said the same and was corrected with the tool on
  12-30. This corrects the header. No instruction of the program changes.
- **What the program does, on the model.** A phase of 5 ticks or more is
  counted, in a row of any length. A shorter one sets the program back by what
  it lacks of 5 ticks, and a longer one gives that back: six phases of 4.5 ticks
  in a row are all seen and of seven some are not, three of 4 ticks and not
  four. A single pulse of 2 ticks between phases of 5 ticks or more is always
  seen, with a count of 0. Between phases of 4 ticks it is not: of those seven
  phases five are counted. A pulse a clock shorter between long phases is seen
  at 37 of the 38 places. That is counted at CLKDIV 19 with the edge at each of
  the 38 clocks of two ticks. The row of 5 ticks, the rows of 4 ticks and the
  pulse are also counted at CLKDIV 1, 2, 3 and 8.
- **A missed phase does not swap low and high.** It counts, with the phase after
  it, as part of the phase before, so three phases become one byte and every
  later byte is still of its own level. The tool reads the bytes in turn as low
  and high, so it leans on this.
- **Tests.** Four new tests in tests/test_capture.py, seven with their cases,
  hold the new sentences: the rows, the pulse of 2 ticks, 7,336 bytes of 30
  random lines that each follow a look at the other level, and the other
  CLKDIVs. All 71 one-change wrong versions of capture.s are caught: 66 by
  tests/test_capture.py, and the 5 that still meet the header by a test of the
  tool, which holds every byte and the clock of its PUSH. Row 47 of the probe
  had an older count, 72 with 67 caught, and has this one now; the check of the
  numbers no longer lists the row as out of date. It was put on the main of
  12-31, after the chip's memory change; the tests of 12-28 passed on it as they
  were. Later on 12-31 it was put on the main that has the WAIT with a limit,
  which capture.s does not use, and everything ran again: 3,409 Python and 163
  chip tests pass.
- **The review, 12-31.** A second Claude session that had not written this
  reviewed the pull request and found two things. The header said a pulse of 2
  ticks is seen "between longer phases"; that holds from 5 ticks on, and the
  header, the page and a test say so now. And the count "66 by
  tests/test_capture.py" was 67 as pushed: the new test of low and high failed
  on two instructions in another order, which changes no byte. It takes the last
  look before each byte now, and 66 and 5 are what the two test files catch.
  programs/capture.s has a list of versions that pass, with nothing in it, so
  the check of the numbers holds "all caught".
- **Still not checked.** These tests run on the model, not on the RTL. No signal
  has been on the pin of a board.

## 12-30-2026 (the memory change after its second push: layout, what is owed)

- **The hardening run of the second push passed** (977b68f: read-back, the
  fallback and the buffer setting). Slow corner 61.64 MHz, which is 3.78 ns
  of slack at 20 ns and 0.44 ns at 16.67 ns. Typical corner 99.44 MHz. No
  setup and no hold violation. Fill 40.8 % of the core, 2,459 flip-flops,
  the four macros 112,508 um2. Routing, LVS and the antenna check are
  clean, and Tiny Tapeout's precheck passed.
- **The buffer setting did on my RTL what the trial said.** No pin over its
  slew limit and no output over its load limit at any corner, where the run
  of part 1 had 18 and 6.
- **60 MHz closes by 0.44 ns, and I do not count on it.** Two layouts of
  one chip differ by about 0.25 ns. 50 MHz stays the clock (12-07) and has
  3.78 ns. The changes that follow are read against this run.
- **Tests on the pushed commit:** 146 suites, 3,573 tests passed, none
  failed. Among them the 14 chip tests and the 3 dead-macro tests of this
  part, and the 12 that Claude wrote from the spec alone before the RTL
  existed. Gate level, the same 150 chip tests on the netlist of this
  layout: 138 passed, none failed, 12 skipped (11 need sigrok, which that
  job does not have, and one test of host timing).
- **The power grid on this layout:** the repository's check, run on this
  layout, finds the grid connected and every supply pin of the four macros
  under a wire of its own net, and no LVS error.
- **Main came in once more,** with pull request 52 (the I2C target after a
  STOP, the Qi reader). It touches no file of the chip.
- **Owed, and red until then.** The proofs do not know the memory change:
  the formal job fails on this branch, and the proof that the netlist
  equals the RTL cannot take the macro yet. The wrong edits are not run
  again on this RTL. docs/host-driver.md and docs/arty-brief.md still
  describe the chip before the change.

## 12-30-2026 (tests of the WAIT with a limit, written before its RTL)

- **The new bit breaks one of the tests from the spec alone, and has to.**
  test_wait_for_every_input set bits 6:4 of its WAIT words, the three that
  docs/isa-v0.md calls ignored. Bit 6 is LIMIT now, so the test sets bits 5:4.
  The other 86 have no WAIT word with one of the three bits set.
- **The section got its tests before the RTL existed,** as read-back and the
  fallback did. From the section's text alone Claude wrote
  test/test_spec_only_wait.py, 11 tests for 21 new rows of docs/promises.md
  (F18 to F38), put the limit into the second model, and froze the files with
  their sha256. It had not opened the brief or what came with it.
- **What they hold:** every X from 0 to 255 runs out after exactly X ticks;
  an input at any look ends the wait and leaves the ticks that were left;
  all 16 inputs at both levels; bits 5:4; a WAIT without the bit; STALLED;
  that nothing but X moves; the delay and the last word behind it; a stop
  and a CLR in the middle; rounds counted by Y; engine 0 in fallback; and a
  random run against the second model.
- **No chip had run them.** They passed on the second model, and noticed each
  of 52 places in which that model was then broken, one at a time. On the
  RTL before the change 10 of the 11 fail, as they must.
- **One sentence was left open and is closed in the section:** "Only three
  things stall: WAIT with its condition false" is no longer true as it
  stands for a WAIT with LIMIT and X = 0. The section says so now. No
  sentence had to be read in two ways.
- **The 12 tests of read-back and the fallback,** frozen before their RTL,
  pass on it: 12 of 12 on 977b68f.
- **Still not checked.** What the entry of 12-28 lists. A test that fails on
  the RTL of the limit can be wrong itself; the sentence it quotes decides.

## 12-31-2026 (WAIT with a limit)

- **A WAIT can give up.** Bit 6 of a WAIT word is LIMIT. With it the wait
  ends when the input has its level or when X is 0, and X goes down by one
  on every tick it stalls. A WAIT without the bit is as it was. The text is
  the section "WAIT with a limit" of docs/isa-v1.md.
- **Why.** A program at a WAIT stayed there for ever if its input never
  came: a sensor that does not answer, a bus with no device, a frame that
  breaks off. Only a CLR from the host got it out. The probe lists this as
  gap D for several programs. In Claude's survey of 12-29, 13 of the 17
  leading entries have a wait with a time limit.
- **X is the counter, and there is no new register.** A counter of its own
  would be 8 flip-flops for each engine and a way to load it, and a WAIT
  word has three free bits, not room for a count. X is loaded by SET or
  MOV as always. The price: a program cannot keep a loop count in X across
  such a wait. Y is free, and a loop on Y around a WAIT with X = 255 makes
  longer limits.
- **It goes on to the next word; it does not jump.** A target does not fit
  in the word either. A program that has to know which way the wait ended
  looks at the input again with JMP PIN.
- **X afterwards is the ticks that were left,** so the same instruction
  measures how long an input took. A limit that ran out and an input at the
  last look both leave 0; the section says so.
- **Bits 5:4 stay ignored, and the ID byte stays 0x6D.** No chip with that
  byte has left this repository's branches. Two more engine changes that
  the survey named (the jump pin set by the program, inputs that read
  output bits) are not in.
- **One sentence of the timing model gets an exception.** "If it stalls,
  PC and all state hold" is true for every stall but this one, in which X
  counts.
- **Cost.** In Claude's scratch layout of 12-30 with this change, on a
  scratch chip of its own, the slack at the slow corner was 5.13 ns at 20
  ns against 5.18 without, and the fill 39.28 % against 38.98 %; two
  layouts of one chip differ by about 0.25 ns. My hardening run of 12-30
  on the memory change ended at 61.64 MHz in the slow corner, 0.44 ns of
  slack at 16.67 ns. X = 0 is now part of what decides the fetch address,
  so the run of this change is the one to read for 60 MHz.
- **The tests were there before the RTL.** 62 tests of the model and the
  assembler, 12 of the engine alone, 7 at the chip's pins, and the two
  random tests with the bit; the entry before this one has the 11 written
  from the section alone. Claude ran them on a scratch chip of its own and
  on 26 versions of it with one fault each: the engine tests fail on every
  one. On my engine before the change 10 of the 12 engine tests, the random
  engine test and 5 of the 7 chip tests fail.
- **Not checked.** The proofs of the engine do not know the exception yet.
  No program in programs/ uses the limit yet, and the probe still lists
  gap D.

## 01-01-2027 (the guest request on the chip as it is on main)

- **Now, and in public.** The request of 12-29 waited for a later chip. If it
  waits for the last change, no days are left for the guests. So they work on
  the chip as it is on main, from a tag that I make after this is merged. I ask
  on public boards, because I do not know enough people to ask. Nobody has been
  asked yet.
- **An AI assistant is allowed.** Claude had proposed at least three guests
  without one, and I had said yes. Now I do not mind if they use one. The price
  is a weaker claim: every result says "AI assistant: none", "used" or "not
  stated", the kinds are counted apart, and a sentence about what people did on
  their own counts only the first (docs/guest-program/record.md).
- **The pages are for strangers.** A result comes by direct message or as an
  issue, under the repository's license. The results go in together on January
  12. A program that comes by January 10 gets the whole check, a later one what
  time allows. The write-up says how many said they would try, how many sent a
  program and how many only a place where they were lost, also if all are 0.
- **The reading list follows the chip:** "The last word", "Far jump", a part of
  "Sentences made exact" and, for who wants them, "WAIT with a limit" and "CRC
  of 32 bits". Claude puts it at about an hour.
- **One fault in mockingbird/run.py.** A run without --time took a WAIT with a
  LIMIT for an engine that waits for good and ended while X was still counting.
  The command also shows LAST and POLYH by their names and takes them with
  --cfg. 7 more tests, 45 in all.
- **The frame memory (pull request 64) and the USB line unit change nothing for
  the five protocols.** A rough program of Claude's for each gives the same
  output on the models of all three, in seven runs.
- **Still not checked.** No person has tried the request or the new reading
  list. Where the documents were thin in the trial of 12-29 is still held back
  and not repaired.

## 01-01-2027 (the guest request gets shorter)

- **A reader stopped at the request itself.** I asked on r/embedded on
  01-01 at about 2 PM. The moderators removed the post within the hour and did
  not say why. One person wrote that the rules were where it stopped being
  fun: "No diagrams, no images no tables. just tons of text."
- **So the request is about 700 words now and was about 1,600.** It opens with a
  picture of a program and the pin it drives, then the set-up. The protocols and
  the reading list are tables, and the rules are a few lines at the end. What is
  asked, what is kept and what I may claim stay as they were.
- **The documents of the chip stay as they are.** They are what the guests test.
  The tag guest-1 stays too: the next post links to the request on main, which
  sends a guest to the tag for everything else.

## 01-01-2027 (a host for naming a line on a board)

- **mockingbird/grab.py is the board's side of the tool that names a line.**
  Grab runs programs/capture.s on an engine behind a link of mockingbird/host.py
  and gives mockingbird/identify.py its pieces; python -m mockingbird.grab PORT
  prints the answer for the line at input 0, which is jc[0] on the Arty. From
  the first status with RX_OVF it keeps the next 15 bytes, or 16, which were
  pushed before the loss, and starts the program again. Claude wrote it on 12-28
  from the description of the driver, which was not in the repository then, and
  it waited for its turn.
- **Against the real driver, 12-31.** The driver has the link as Grab expected
  it, and no line of Grab changed. The command line ran for the first time
  through the driver and the port of tests/bridge_model.py, with the model of
  the chip behind it: a UART line of 115,741 baud at input 0 is named, and the
  port met nothing that the bridge does not promise.
- **What a serial link costs.** The 3,800 drawn lines at 30 us a frame, 64
  frames in a call: 2,884 right, 910 not named and 6 wrong with no pause between
  two calls; 2,377, 1,419 and 4 with pauses of 1 to 3 ms; 1,467, 2,107 and 226
  with 16 ms, the latency timer of an FTDI chip as delivered. Of 5,000 lines to
  refuse, 75 get a wrong name with 1 to 3 ms. The command line warns when a byte
  was lost in the capture of its answer: that stands under 225 of the 226 and
  under all of the 75, and also under 998 of the 1,467 right answers at 16 ms.
  python -m mockingbird.grab lines makes the table again. The numbers prepared
  on 12-28 were from the third version of the tool and are not used.
- **A capture ends at the first rest of 0.25 s**, which the host of the tool's
  tests does not. A line of short messages with longer rests gives one message
  to a capture and may get no name; quiet=SECONDS on the command line sets the
  rest, and under a "cannot tell" after a rest the command line says so.
- **Cost.** Nothing on the chip. The cures are the driver's, the latency timer
  set down or reading while it writes, or a deeper buffer; none is built here.
- **Still not checked.** No board and no real port: the two lines that open the
  port have not run, and the pauses are assumed. On the Arty the time of a call
  of 64 frames has to be measured, and the row with that pause put into the
  table.
- **One review, 1-1**, by a Claude session that had not written it: seven things
  to repair, each confirmed by a run and repaired. The two that change what the
  command does: the warning was missing under a capture of one piece that ended
  at a lost byte, which 14 of the 15 wrong answers without a warning were, and
  an engine number of 4 made a PEEK of every POP. The others were sentences of
  the page; docs/ai-use.md has them.
- **Tests.** 27 in tests/test_grab.py. Of 78 one-line faults in grab.py they
  notice 75, and the other 3 change nothing; 16 of the faults are the
  reviewer's, and 8 of those had passed. The file names capture.s, so the 71
  wrong versions of that program ran again: all caught. 3,443 Python and 163
  chip tests pass.
- **A date corrected.** The entry of 12-28 on the header of capture.s and its
  part in docs/ai-use.md said "On 01-01" of work done on the evening of 12-31;
  they say 12-31 now.

## 12-31-2026 (the proofs with the limit of a WAIT)

- **The engine proof is redone on my RTL of the limit** (7faeb4d). The formal
  job was red on this branch: on the commit of the RTL at E5_stall, as the
  entry after this one says, and after main came in at E12_fetch_cases, which
  the tool happened to name first. Both failed for one reason. The proof still
  held that a WAIT is blocked whenever its input is at the wrong level, and
  that a stalled engine keeps all its state. Claude changed nothing in src/,
  and no statement fails on the RTL.
- **E5 now says what the section says.** A WAIT with bit 6 set is blocked only
  while X is not 0. In its stall X was not 0 and goes down by one; everything
  else holds, and in every other stall X holds too. E6 is as it was: a WAIT
  that completes leaves X alone, whichever way it ended.
- **E13 is new: X is the most ticks it stalls.** The proof counts the ticks on
  which a WAIT with LIMIT stalled since an instruction last completed. X is
  always what it was then less that count, and a WAIT with LIMIT that is tried
  after that many completes whatever its input shows. So no engine is blocked
  at such a word for more than 255 ticks.
- **The other proofs did not have to change.** The chip, FIFO and host port
  proofs pass as they are. The proof that the model and the RTL are the same
  machine passes with its program untouched: it always compared X after a
  stall, and now finds it one less on both sides, in 256 cases more.
- **Are the proofs awake.** 24 broken engines for the limit are all caught,
  which makes 111 of 111, and the 3 edits that change nothing pass. With E13
  taken out the older statements still catch each of the 24. The model proof
  notices 7 of 7 faults of the limit planted in the model, 133 of 133 in all,
  and all 111 broken engines. Two new searches reach a limit that runs out and
  an input that comes with ticks left. The engine proof passes with the second
  proof engine too.
- **Checks that changed.** E5 and what the proof calls blocked, for the two
  sentences of the Timing model that the section amends. Two older broken
  designs edit lines that the limit rewrote, and are written again for the new
  text with the same fault.
- **Still not checked.** The wrong edits on this RTL and the netlist proof on
  this layout, which the entry after this one lists as owed.

## 01-01-2027 (made ready for a round of twenty programs)

- **Why this comes first.** On 01-01 I agreed to a round of twenty programs by
  Claude, in five pull requests of four and one for the docs, which I merge one
  after the other without a rebase in between. One thing would have stopped the
  first of them, the tool for wrong versions, and two more would have got in the
  way later in the round. This puts the three right before any program is
  written. It adds no program and changes nothing in src/.
- **The tool for wrong versions reads five more forms.**
  verification/wrong-programs/run.py refused a program with a JMPF, a WAIT with
  LIMIT, .cfg LAST, .cfg POLYH or CRC SWAP. No program on main has one; a trial
  program with all five, which is not in the repository, turned two tests red:
  the one that asks for a version of every word of every program, and the one in
  tests/test_far_jump.py that excuses a program with a LAST line, which looked
  for it only before the file's first semicolon. The faults are made by rule as
  before: a JMPF gets what a JMP gets, a WAIT with a limit also loses the limit,
  a SWAP becomes a load of zeros, LAST and POLYH are one off. For the 62
  programs on main the tool makes the same 6,924 versions as before. The one
  review found a way past the tool that main does not have. LAST is kept in
  START's register, so a LAST line that the rules cannot read, in hex or not at
  the start of its line, was accepted when the program also had a START line,
  and got no wrong version. The tool now counts the lines that are settings as
  well, and refuses such a program.
- **The job programs runs in parts.** One job had three hours for all programs
  of a pull request, and the last pull request of a round holds twenty. By the
  times of single programs that would not fit; nobody ran it to see. Now a
  first job lists the programs, each gets a job of its own, and a last job with
  the old name, which is the name the rule for main asks for, fails unless the
  list was made and every part passed. tests/test_programs_job.py runs that
  last step on the 112 results it can be handed: it passes in three.
- **32 more recordings,** of sigrok-dumps like the 37 before: JTAG, SWD, CEC,
  J1850 VPW and DS18B20, for five of the programs of the round. They come now so
  that five pull requests need not all change tests/recordings/README.md. No
  test plays them yet. The folder is 1,011 kB now, 276 before. The test that
  compares every recording with sigrok-cli's export got a second export: of the
  two CEC files, which name channel 4 alone, sigrok-cli 0.7.2 writes a VCD in
  which the wire never changes, while its decoder reads the messages. That
  second export has no times, so since the review the sample rate that
  sigrok-cli prints with it is compared with the reader's too.
- **Four headers said WAIT has no time limit,** which is not true since 12-31:
  dht22.s, ir_nec_rx.s, pulse_width.s and manchester_rx.s. They say now that
  these programs do not use the limit. No instruction changes. Three of them
  had no list of wrong versions and have one now: 88 versions with 8 that pass,
  149 with 18, 86 with 4, each with its reason, one of them a hole in the tests
  of ir_nec_rx.s.
- **Still not checked.** No program uses the five forms yet, so the new rules
  have made versions only of the program in the tool's own test. Nothing has
  been played from the new recordings.

## 12-31-2026 (WAIT with a limit: the RTL, its tests and its layout)

- **The RTL is in, and only src/engine.v changed** (7faeb4d, 12-30): 8 lines
  in and 5 out by git's count. No flip-flop is new: the layout has 2,459, as
  the one before it had.
- **Every test that was written before the RTL passes on it.** On my laptop:
  the engine tests 66 of 66, the 7 at the chip's pins, the 11 that Claude
  wrote from the section alone, and every suite: 149 suites, 3,729 tests
  passed, none failed, 6 skipped. On GitHub, on the pushed commit: 3,721
  passed, none failed, 14 skipped. GitHub skips the 8 tests against
  Microchip's EEPROM model, which it does not have.
- **The hardening run of this commit passed** (run 52890339136). Slow corner
  64.02 MHz, which is 4.38 ns of slack at 20 ns and 1.05 ns at 16.67 ns.
  Typical corner 102.94 MHz. No setup and no hold violation, no pin over its
  slew limit and no output over its load limit. Fill 40.7 % of the core.
  Routing, LVS and the antenna check are clean, and Tiny Tapeout's precheck
  passed.
- **The limit cost no slack that this run shows.** The run of the memory
  change had 61.64 MHz and 40.8 %. A new layout places every cell anew, so I
  do not count the 0.60 ns more as a gain. 50 MHz stays the clock (12-07).
- **Gate level,** the same 157 chip tests on the netlist of this layout: 145
  passed, none failed, 12 skipped (11 need sigrok, which that job does not
  have, and one test of host timing). The repository's power check (run
  52909896741) finds the grid connected and every supply pin of the four
  macros under a wire of its own net.
- **Main came in,** as it stood after pull requests 54, 55, 56 and 46
  (4165e21). Nothing collided. Claude had run every suite on the merged files
  with my RTL: 149 suites, 3,727 tests passed, none failed, 14 skipped.
- **Owed, and red until then.** The proofs of the engine are not redone for
  the limit: the formal job failed on the pushed commit at E5_stall, the
  property that a stalled engine holds all its state, and stays red until they
  are. The proof that the netlist equals the RTL is not run on this layout,
  and the wrong edits are not run on this RTL. No program uses the limit yet,
  and the probe still lists gap D.

## 12-31-2026 (tests of the frame memory, written before its RTL)

- **The new command breaks two places of the tests from the spec alone, and
  has to.** They sent host command 7 to show that it did nothing. It is the
  MEM frame now. The test of commands 6 and 7 keeps its half on command 6,
  and the two random runs send command 7 with reg 7, the PC frame, which
  changes nothing. Row C8 of docs/promises.md quotes the new sentence.
- **The section got its tests before the RTL existed,** as read-back, the
  fallback and the WAIT with a limit did. From the section's text alone
  Claude wrote test/test_spec_only_frame.py, 19 tests for 60 new rows of
  docs/promises.md (K8 to K65, D6, D7), put the memory into the second
  model, and froze the files with their sha256. It had not opened the design
  note, the brief or what came with it.
- **What they hold, all through the pins:** PUT and GET; that a byte needs
  three edges and the memory gives one every third clock, to the edge; what
  a write costs a read that has not started; RECORD and FEED on every
  engine; pointer writes at the edge of a write or a take; the loop; full,
  empty and each of the 8,192 bytes; reset; replies taken while a byte
  moves; the PC frame at every tick of a program; the host refused on the
  two FIFOs; a link that goes first; CLR; and a random run against the
  second model.
- **No chip had run them.** They passed on the second model, and noticed
  each of 136 places in which that model was then broken, one at a time.
  Earlier such runs found five breaks that no test noticed; four checks were
  added before the freeze. On the RTL before the change all 19 fail, as they
  must.
- **Two sentences could be read in two ways and were reworded first:** what
  a byte costs that is written at the edge at which a read ends, and at
  which clock a PC frame takes the PC. No reading had to be taken.
- **Still not checked.** What the entry of 12-28 lists. A test that fails on
  the RTL of the memory can be wrong itself; the sentence it quotes decides.

## 12-31-2026 (the proofs with the frame memory)

- **The proofs know the frame memory, and no statement fails on my RTL of
  it** (f646e0c). The formal job was red on that commit, and four proofs had
  fallen behind the RTL. The engine's lacked the statements about the limit,
  which are in now through a merge of isa/wait. Those of the host port, of
  the chip and of the model against the RTL did not know the memory. Claude
  changed nothing in src/.
- **The spec was not true in two corners.** In both the RTL and the model
  agree, and WP ends equal to RP: the memory counts as empty with bytes still
  in it. The first came out of the proofs: with REPEAT on and BEGIN at WP + 1,
  the take of the byte at END fills the memory. A byte written at that very
  edge, and a PUT whose reply said FULL = 0 before it, are written all the
  same. The second was found by a second Claude session that reviewed the
  proofs after they had passed: RECORD writes a byte at the edge at which the
  host writes RP = WP + 1, with or without REPEAT. The statement had left out
  edges with a pointer write and did not say so. It looks at them now.
- **The new wording is Claude's proposal:** "RECORD never writes to a full
  memory; a PUT can", and the point "A write while a loop plays" in
  docs/isa-v1.md. It is mine to accept, or to strike and change the RTL
  instead. Until then the text describes what the chip does.
- **What is proven now.** In the chip proof F1 to F14, for any output of the
  macro: what is written and where, reading ahead, GET and PUT, and how the
  registers move; K10 to K13 and T1 for RECORD, FEED and the status byte. In
  the host port's proof the reply of a MEM frame. In the model proof every MEM
  frame, and RECORD, FEED and reading ahead for every pair of engines.
- **Are the proofs awake.** 95 new broken chips and 21 new broken host ports:
  all are caught but one that changes nothing. Of 75 new faults in the model
  73 are noticed, and the other two change nothing that the proof claims. The
  model proof does not see the clock in which the macro reads, so one broken
  chip of 286 passes it for that reason; the chip proof catches it.
- **Each corner has a test from the spec alone,** the 20th and 21st of the
  memory, with rows K66 to K74 of docs/promises.md. Both were written after
  the RTL but without reading it, and passed at their first run. None of the
  tests before them had noticed the false sentences.
- **Checks that changed.** S1, S4, I2, I3 and T1 know FEED and RECORD, and
  rules 2 and 4 of verification/model/prove.py say what the model is told
  about a PUT, a GET and a reset. Broken designs and planted faults that quote
  changed lines are written again; none is taken out. Seven wrong versions of
  programs/eth_tx.s come off the list of those that may pass: a test that
  came with the memory catches them, so 222 of 234 are caught and not 215.
- **Still not checked.** The wrong edits on this RTL. That FEED names an
  engine which a smaller Chip of the model lacks is left out of the model
  proof.

## 12-31-2026 (frame memory)

- **The chip gets a memory for whole frames.** 8,192 bytes in one macro of
  the process, beside the four engines: a queue of bytes with a write and a
  read pointer. The host fills it and one engine's TX FIFO is fed from it,
  or one engine's RX FIFO is emptied into it and the host reads it later.
  The text is the section "Frame memory" of docs/isa-v1.md.
- **Why.** A FIFO holds 16 bytes, and the host moves one byte in a frame of
  196 clocks. So a frame longer than a FIFO went out or came in only as fast
  as the host: the Ethernet sender stops at 108 bytes, the receiver at 150.
  In Claude's survey five other entries have a memory that feeds their
  engines. It also uses area that stood empty: the die was 40.7 % full.
- **A queue beside the engines, not a memory that a program addresses.** A
  program uses PULL and PUSH as before, so no program changes and
  src/engine.v is not touched; its tests and proofs stay as they are. A
  memory with an address register in the engine would let a program play a
  large EEPROM, and would open the engine once more. It is not in.
- **8 KB in one macro of 4,096 words,** two bytes to a word. It holds five
  Ethernet frames of the largest size. The 4 KB macro, which holds two, was
  the fallback and was not needed. In Claude's scratch layouts the macro
  routed at the right edge of the die and not at the left, under the pins.
- **A head register, and three clocks for a byte.** The macro reads in about
  9 ns at the slow corner, so nothing but a register follows its output: the
  byte at the read pointer is read ahead into the head, and every taker
  takes the head. The macro has one port, and a write goes first. So the
  memory takes a byte on every clock and gives one on every third; a program
  that pulls faster stalls.
- **Everything through host command 7,** the last free one, with its reg
  field for eight things. No register that exists got a new bit. A pointer
  frame reads the pointer; it writes only with bit 15 of its data set, so a
  host can ask where the write pointer stands, which is the length of what a
  program received.
- **RECORD and FEED behave like a link,** by the same sentences: decided on
  the flags before the edge, the host refused on the FIFO that is in use,
  and an enabled LINK goes first. REPEAT sends the bytes between two marks
  again and again with no host.
- **The program counter is in the reply of one of these frames.** On a
  STATUS frame it would have broken "fields a command does not use are
  ignored", on a PEEK two sentences of the read-back section; both are held
  by frozen tests.
- **The ID byte stays 0x6D,** and the assembler has no new word. Command 7
  is not reserved any more: docs/isa-v1.md says so now, and two tests that
  sent it as a reserved command were changed.
- **60 MHz.** In Claude's two scratch layouts with the macro at this place,
  each on a scratch chip of its own, the die was 63.4 % full and the slack
  at the slow corner +4.53 and +5.14 ns at 20 ns, +1.20 and +1.81 ns at
  16.67 ns; my hardening run of isa/wait on 12-30, without the memory, had
  +4.38 and +1.05 ns (64.02 MHz). Layouts of different netlists differ by
  more than 1 ns, so these say that the place works and not what 60 MHz will
  be. The chip is stated at 50 MHz, as chosen on 12-07, and I accepted on
  12-30 that 60 MHz may go with this change.
- **What the Ethernet programs gain.** In the model, with the words as they
  are, at 60 MHz: 255 bytes out (the sender's count is one byte), 1,518
  bytes in, five such frames 9.6 us apart. The memory lifts the length limit
  and not the clock limit: at 50 MHz the same words make 8.33 Mbit/s.
- **The tests were there before the RTL.** 64 tests of the model, 20 at the
  chip's pins, and the random chip test with frames of every kind. Claude
  ran them on a scratch chip of its own and on 64 versions of it with one
  fault each: the chip tests fail on 62, and the other two show at no pin in
  simulation (a read repeated while one is under way, and the macro's delay
  pin, which the model ignores). On a chip without the memory all 20 chip
  tests fail. The bench of macros that do not work has a dead model of the
  new macro too: engine 0 in fallback has to run with all five dead.
- **Not checked.** The macro itself: IHP's model stands in for it. A byte
  that was never written. The proofs do not know the memory yet. No program
  in programs/ needs it, and mockingbird/host.py has no methods for it yet.

## 12-31-2026 (tests of the line unit, written before its RTL)

- **The new instructions break five tests from the spec alone, and have
  to.** Four chip tests ran opcodes 11 to 13 as reserved ones or quote a
  sentence that the section rewrites, and the fallback test wrote registers
  1 and 2 of engine 0's second bank as reserved ones. Each now leaves alone
  what the unit took. Rows F17, W7 and D5 of docs/promises.md quote the
  sentences as they read now.
- **The section got its tests before the RTL existed,** as the frame memory
  did. From the section's text alone Claude wrote
  test/test_spec_only_line.py, 27 tests for 100 new rows of docs/promises.md
  (U6 to U98, D8 to D14), put the unit, RECV, SEND and CRCB into the second
  model, and froze the files with their sha256. It had not opened the design
  note, the plan or what came with them, and was told no result of any RTL.
- **What they hold, all through the pins:** a packet out and in, edge for
  edge, at the section's three settings; stuffed bits; what begins and ends
  a packet; a byte and an end that wait for RECV; bits of 7 to 10 clocks;
  lines that cross with both low or both high for a moment; every value of
  LINEDIV; the time before an answer; CRCB; a random run against the second
  model.
- **The receiver changed once before the RTL, and the tests with it.** The
  first one read D+ alone. The one I chose reads both lines: a line that
  falls sets the bit clock, and a bit compares a level that stays while both
  lines are high. On 01-01 Claude wrote the second model's bit clock and
  receiver again from the nine new passages and changed 9 of the 27 tests;
  five had expectations that the new rules make different.
- **No chip had run them.** They passed on the second model, and noticed
  each of 230 places in which that model was then broken, one at a time.
  Each such run first found breaks that no test noticed (16, then 3 of the
  new rules); a check was added for each before the freeze. On the RTL
  before the change all 27 fail, as they must.
- **Ten places of the section could be read in more than one way or said
  nothing.** All were asked about first, and the section says each now.
- **Still not checked.** What the entry of 12-28 lists. A test that fails on
  the RTL of the unit can be wrong itself; the sentence it quotes decides.

## 12-31-2026 (line unit)

- **The chip gets a line unit for USB.** One unit beside engine 0: the bit
  clock, the receiver and the sender of a USB line, at full speed (12
  Mbit/s) or low speed (1.5 Mbit/s). It gives a program whole bytes and
  takes whole bytes from it, with the bit stuffing and the end of a packet
  done on the way. The text is the section "Line unit" of docs/isa-v1.md.
- **Why.** A full-speed bit is four clocks at 48 MHz, and an engine needs
  several ticks for a bit, so no program can follow that line. In Claude's
  survey the leading entries list full-speed USB. I chose on 12-31 to add
  it, against Claude's advice to leave it out as catching up and not an
  edge.
- **The unit knows bits and bytes, the program knows packets.** PIDs,
  addresses, CRCs and handshakes stay in programs, so the chip is still an
  emulator that programs make into a device. A unit that knew packets would
  have been a USB core beside the engines.
- **One unit, on engine 0, on fixed pads.** D+ is uio[0] and D- is uio[1].
  In Claude's scratch layouts on a scratch frame memory, one unit on fixed
  pads routed clean at 65.3 % full with 5.59 ns to spare at 20 ns. One unit
  on pads chosen by a register, and four units either way, did not route:
  the chip with the frame memory is near its limit.
- **Full speed is stated at 48 MHz, and the chip stays at 50.** The unit
  counts clocks: INC 1 and MOD 4 make a bit of four. At 50 MHz a full-speed
  bit would be 80 or 100 ns where the standard asks 83.33 ns within 0.25 %.
  Low speed works at 50 MHz, with INC 3 and MOD 100: an edge is at most 13.4
  ns from its place and a device may be 95 ns off.
- **A bit for low speed.** LINECFG bit 1 swaps the idle level. Low-speed USB
  is a stretch goal the competition's page names, and a program alone
  reached it only in part.
- **LINECFG has two bits, ON and LOW, and ON = 0 holds the unit in its reset
  state.** So a host gets a clean unit with two writes and no frame of its
  own. LINEDIV and LINECFG are registers 1 and 2 of engine 0's second bank;
  no register that exists got a new bit.
- **Three instructions.** RECV takes a byte, or jumps at the end of a
  packet, or stalls. SEND gives OSR to the unit, or stalls while the byte
  before is held. CRCB takes a whole byte into the CRC register over eight
  ticks without stalling: a byte in one tick would have put eight XOR stages
  in every engine. It has an opcode of its own, so CRC and its ignored bits
  stay as they are. Opcodes 14 and 15 stay reserved.
- **The ID byte stays 0x6D.** No chip with that byte has left the
  repository's branches.
- **Not the unit's:** the bus reset, the pull-up that tells a host the
  speed, the host's side of a bus, high speed.
- **The time before an answer is the program's.** The standard allows 2 to
  6.5 bit times. The unit keeps none: a SEND right after the RECV that took
  the end is on the line after 0.75 bit times at 48 MHz. A program counts 7
  to 22 ticks there, 88 to 222 at low speed.
- **The receiver reads both lines, each for itself.** The first draft read
  D+ alone and fell short of two things the standard says a receiver must
  do: with both lines low for the 14 ns allowed where they cross it read
  edges 7 ns out of place, not 18.5, and it missed an end of 82 ns in about
  one place of a hundred. On 01-01 I chose the fuller receiver, after a look
  at how other entries receive and a layout of it beside the first. A line
  that falls sets the bit clock, and the level is D+ except while both lines
  are high. Measured on the model, it reads the standard's worst edges with
  both lines low at every crossing, at 48 and 60 MHz and at low speed, and
  takes every end of 63 ns or more. A sender from 3.5 % fast to 7 % slow is
  read at four clocks a bit.
- **What is left:** where the two kinds of crossing, J to K and K to J,
  differ, the edges have half the difference less room. With both lines low
  for 14 ns one way only, or both high one way only, it reads edges 12 ns
  out of place at 48 MHz where the standard allows 18.5, 24 ns at 60 MHz,
  and at low speed 125 ns, which covers what a device must read (75) and not
  what a host must (152). With one line 14 ns late both ways, so both low
  one way and both high the other, it reads 5 ns at 48 MHz, 17.5 at 60 MHz
  and 25 at low speed. The standard gives its 14 ns for both lines low and
  no time for both high. A sender within its own limits, as a port with no
  hub before it, is read in all of these. The chip has no input that
  compares the two lines, and a receiver that reads each four times a bit
  has no better mark of a crossing than the line that falls. The section
  says so.
- **The tests were there before the RTL.** 94 tests of the model, 14 of the
  engine alone with the bench in the unit's place, 23 at the chip's pins,
  and both random tests with the new instructions and packets on the line.
  Claude ran them on a scratch chip of its own and on 68 versions of it with
  one fault each: the tests fail on 62, two of the others cannot happen, one
  shows at no pin, and three show only in cases that none of these tests
  builds (a cut SYNC at the first look after ON = 1, and a line that the far
  end moves at the very edge at which the unit gives the pads back).
- **Existing checks that changed.** Opcodes 11 to 13 are not reserved any
  more: three tests and one fault of the model proof that used them as
  reserved use 14 and 15. mockingbird/player.py counts the bit number of a
  CRCB as state and passes over no clock while the unit is on. The random
  chip test's default run is 260,000 clocks, was 199,000: with the line's
  rounds no seed reached its first reset in the old length. Its seeds are
  new, and eleven counts that had a minimum in the default run have none
  now: the line's rounds take their share of a run, so the older rounds come
  up less often, and none of 48 seeds reaches all of them. The commit names
  the eleven, and the long run still requires each.
- **Cost.** The chip bench simulates 20.8 ms more for the unit's tests at
  the pins and 1.2 ms more in the random run, about 20 minutes more for the
  gate-level job of every push (it took 107 minutes for 118.7 ms on the
  frame memory's push).
- **Not checked.** The pads' drivers, a cable, a real host or hub: the far
  end of every test is code of Claude's that follows the standard's rules,
  read by sigrok's decoders in one test. The standard's numbers are read in
  USB 2.0 itself. The proofs do not know the three instructions yet, so the
  formal job is red on this branch. The day this stops is January 9: if it
  is not merged by then, the chip goes on without it.
