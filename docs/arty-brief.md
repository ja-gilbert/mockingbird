# Brief: fpga/arty_top.v

Jamie writes this wrapper, its constraints file and its build script. Claude
wrote the host driver, the bench and this brief, not the wrapper.
How the three files came to be written is in docs/ai-use.md under 12-28-2026.

State on 01-02-2027: the three files are in `fpga/`. They were built for the
chip of 12-28, before its program memory became macros. Today's chip needs one
file more, which is not there yet: `docs/arty-memory-brief.md`.

## Goal

Put the chip, exactly as it is in `src/`, on a Digilent Arty A7-100T, so that
the programs in `programs/` drive real pins and real devices. The competition
page says: "If you have access to an FPGA, consider using it to test your RTL
before the ASIC flow." Nothing under `src/` changes for this. If something in
`src/` seems to need a change to work on the board, that is a finding: stop
and say so.

The wrapper is everything around the chip that the Tiny Tapeout demo board
would otherwise be: a 50 MHz clock, a reset, a host, and wires from the
chip's 24 pins to connectors. Three new files, all in a new folder `fpga/`:

| File | What it is |
|---|---|
| `fpga/arty_top.v` | the top module `arty_top` (more modules in the same folder are fine) |
| `fpga/arty.xdc` | the pins and the clocks, for Vivado |
| `fpga/build.tcl` | synthesis to bitstream in one command |

The host is the part with real design in it. On the demo board the host is a
microcontroller on the chip's SPI host port. Here the first host is your PC,
through the USB cable that is already plugged in: the wrapper holds a small
bridge that turns bytes from the board's USB serial port into frames on the
host port and sends the replies back. The Raspberry Pi Pico 2 you ordered
can be the host later, on Pmod JB, with the same wrapper and one switch.

## The board

All of this is from Digilent's pin file (`Arty-A7-100-Master.xdc` in
github.com/Digilent/digilent-xdc) and the Arty A7 reference manual, except
where a line says otherwise.

- The FPGA is an XC7A100T in the CSG324 package, speed grade -1. In Vivado
  the part is `xc7a100tcsg324-1`.
- Every pin here is 3.3 V (`LVCMOS33`). Nothing above 3.4 V may ever touch a
  pin: no 5 V device on a Pmod.
- A 100 MHz oscillator is on pin E3.
- The red RESET button is on C2. It reads 1 at rest and 0 while pressed.
- The four slide switches read 1 in the up position. The four green LEDs
  light on a 1.
- The USB cable carries two things through one FT2232 chip: JTAG, which
  Vivado uses to load the FPGA, and a serial port. They do not disturb each
  other. Digilent names the serial pins from the PC's side: `uart_txd_in`
  (A9) is what the PC sends, `uart_rxd_out` (D10) is what the PC receives.
- Four Pmod connectors, twelve pins each: pins 1 to 4 and 7 to 10 are
  signals, 5 and 11 are ground, 6 and 12 are 3.3 V. JA and JD have a 200 ohm
  resistor in series with every signal, so a wiring mistake there cannot
  hurt a pin. JB and JC have none.
- The 16 MB SPI flash that can hold the FPGA's configuration is also wired
  to ordinary pins. Its clock is on L16. That pin is on the schematic and in
  the LiteX project's board file, and it is missing from Digilent's pin
  file (Digilent's own staff say so in their forum), so it is the first
  thing to doubt if the flash does not answer. Which flash is fitted depends
  on the board's revision: a Micron N25Q128A (ID bytes `20 BA 18`) or a
  Spansion S25FL128S or S25FL127S (`01 20 18`).
- The Ethernet PHY is a TI DP83848J at management address 1. It runs only
  when the FPGA gives it a 25 MHz clock on `eth_ref_clk` and holds
  `eth_rstn` high. Its identifier registers 2 and 3 read `0x2000` and
  `0x5C90` (TI's datasheet). Its reset input wants at least 1 us low.

## The pins

The port names of `arty_top` are fixed, because the bench connects to them
by name. Where Digilent's pin file has a name, it is that name.
`docs/arty-memory-brief.md` adds one port later, `btn[3:0]`.

| Port | Direction | FPGA pin | On the board |
|---|---|---|---|
| `CLK100MHZ` | in | E3 | oscillator |
| `ck_rst` | in | C2 | RESET button, 0 while pressed |
| `sw[3:0]` | in | A8, C11, C10, A10 (`sw[0]` first) | slide switches |
| `led[3:0]` | out | H5, J5, T9, T10 | green LEDs |
| `uart_txd_in` | in | A9 | serial, from the PC |
| `uart_rxd_out` | out | D10 | serial, to the PC |
| `ja[7:0]` | inout | G13, B11, A11, D12, D13, B18, A18, K16 | Pmod JA pins 1, 2, 3, 4, 7, 8, 9, 10 |
| `host_cs_n` | in | E15 | Pmod JB pin 1 |
| `host_mosi` | in | E16 | Pmod JB pin 2 |
| `host_miso` | out | D15 | Pmod JB pin 3 |
| `host_sck` | in | C15 | Pmod JB pin 4 |
| `host_rst_n` | in | J17 | Pmod JB pin 7 |
| `jc[4:0]` | in | U12, V12, V10, V11, U14 | Pmod JC pins 1, 2, 3, 4, 7 |
| `jd[6:0]` | out | D4, D3, F4, F3, E2, D2, H2 | Pmod JD pins 1, 2, 3, 4, 7, 8, 9 |
| `qspi_cs` | out | L13 | flash chip select, active low |
| `qspi_sck` | out | L16 | flash clock (see above) |
| `qspi_mosi` | out | K17 | flash DQ0 |
| `qspi_miso` | in | K18 | flash DQ1 |
| `qspi_wp_n` | out | L14 | flash DQ2, write protect |
| `qspi_hold_n` | out | M14 | flash DQ3, hold |
| `eth_mdc` | out | F16 | PHY management clock |
| `eth_mdio` | inout | K13 | PHY management data |
| `eth_rstn` | out | C16 | PHY reset, active low |
| `eth_ref_clk` | out | G18 | 25 MHz to the PHY |

The four Pmods, one job each:

- **JA: the chip's eight pads**, pins 8 to 15 (`uio[0]` to `uio[7]`), one
  pad per Pmod pin, in order. These are the only chip pins that change
  direction, so they sit behind JA's resistors: two drivers on one wire
  there is a wrong reading, not a damaged pin.
- **JB: a host on a Pmod**, in the order of Digilent's SPI Pmods (chip
  select, MOSI, MISO, clock) plus a reset.
- **JC: the chip's inputs** 0 to 4 (`ui[0]` to `ui[4]`).
- **JD: the chip's outputs** 0 to 6 (`uo[0]` to `uo[6]`), also behind
  resistors.

What each chip pin was for in the programs of 12-22-2026, when this was
planned, and where it goes. More programs use more of the pins today; each
names its pins in its `.pin` lines.

| Chip pin | Programs use it as | Wrapper |
|---|---|---|
| input 0 | SPI MISO, JTAG TDO | `jc[0]`, or the flash while `sw[1]` is up |
| input 1 | UART RX, PS/2 clock | `jc[1]`, or the PC's serial line while `sw[0]` is up |
| input 2 | PS/2 data, SPI target CS | `jc[2]` |
| input 3 | SPI target SCK | `jc[3]` |
| input 4 | SPI target MOSI | `jc[4]` |
| inputs 5, 6, 7 | host CS, SCK, MOSI | the bridge, or JB while `sw[3]` is up |
| output 0 | UART TX, WS2812 data | `jd[0]`, and to the PC while `sw[0]` is up |
| output 1 | nothing yet | `jd[1]` |
| output 2 | SPI CS, JTAG TCK, MDC | `jd[2]`, the flash while `sw[1]`, the PHY while `sw[2]` |
| output 3 | SPI SCK, JTAG TDI | `jd[3]`, the flash while `sw[1]` |
| output 4 | SPI MOSI, JTAG TMS | `jd[4]`, the flash while `sw[1]` |
| output 5 | SPI target MISO | `jd[5]` |
| output 6 | SWCLK | `jd[6]` |
| output 7 | host MISO | the bridge and `host_miso`, always both |
| pad 8 | SDA, MDIO | `ja[0]`, or the PHY while `sw[2]` is up |
| pad 9 | SCL | `ja[1]` |
| pad 12 | SWDIO | `ja[4]` |
| pads 10, 11, 13, 14, 15 | nothing yet | `ja[2]`, `ja[3]`, `ja[5]`, `ja[6]`, `ja[7]` |

`jd` always shows the chip's outputs, whatever the switches say, so a logic
analyzer on JD sees every protocol.

## The four switches

Each switch connects one thing on the board to the chip. All down is the
plain setting: PC as host, every chip pin on its Pmod.

**`sw[0]` up: the serial port belongs to the chip.** `uart_rxd_out` carries
chip output 0 and chip input 1 gets `uart_txd_in`, so the programs
`uart_tx.s` and `uart_rx.s` talk to a terminal on the PC. The bridge hears
an idle line and sends nothing while the switch is up. This is how a UART
byte reaches the PC with no extra hardware: load and start the programs
with the switch down, then push it up. Down: `uart_rxd_out` is the bridge's
and input 1 is `jc[1]`.

**`sw[1]` up: the flash is on the SPI master's pins.** `qspi_cs`, `qspi_sck`
and `qspi_mosi` carry outputs 2, 3 and 4, and input 0 gets `qspi_miso`.
Down: `qspi_cs` is 1, `qspi_sck` and `qspi_mosi` are 0, input 0 is `jc[0]`.
`qspi_wp_n` and `qspi_hold_n` are always 1.

**`sw[2]` up: the PHY is on the MDIO program's pins.** `eth_mdc` carries
output 2. `eth_mdio` is pad 8: driven with the pad's level while the pad's
direction bit is set, let go otherwise, and it is what pad 8 reads. `ja[0]`
is let go. Down: `eth_mdc` is 0, `eth_mdio` is let go, pad 8 is `ja[0]`.
`eth_ref_clk` and `eth_rstn` do not depend on the switch.

**`sw[3]` up: the host is on Pmod JB.** Inputs 5, 6 and 7 get `host_cs_n`,
`host_sck` and `host_mosi`. The bridge's frames go nowhere, and a break on
the serial line resets nothing. `host_rst_n` low resets the chip. Down: the
bridge is the host and `host_rst_n` is ignored.

## The blocks

**Clock.** The chip runs at 50 MHz: half of `CLK100MHZ`. Make it with one
flip-flop that toggles on every rising edge of `CLK100MHZ`, and put its
output through a `BUFG`, Xilinx's primitive that puts a signal on the
FPGA's clock network. Everything else in the wrapper runs on that 50 MHz
clock. Vivado knows `BUFG` without a declaration, and the bench brings a
one-line stand-in for it. (The other way to get 50 MHz is an MMCM, the
FPGA's clock synthesizer. It is what a design with several clocks would
use. It buys nothing here, and the bench could not simulate it.)

**Reset.** The chip's `rst_n` is low:

- for at least 64 clocks after the FPGA is configured, with no button
  pressed, and then goes high by itself;
- while the RESET button is pressed, and at least 64 clocks longer;
- after a break on the serial line (below), while `sw[3]` is down;
- while `host_rst_n` is low and at least 64 clocks longer, while `sw[3]` is
  up.

It changes only at a rising edge of the chip's clock, because the chip's
reset is synchronous. The button and `host_rst_n` come from outside, at any
moment: they need the same two flip-flops the chip puts on its own inputs.
`eth_rstn` is the same signal as `rst_n` (64 clocks are 1.28 us).

**The chip.** One instance of `tt_um_ja_gilbert_mockingbird`, named `chip`,
with `ena` tied to 1. The bench looks at the chip's ports under that name.
The chip synchronizes all sixteen inputs itself, so its inputs are wired
straight to the pins.

**The pads.** A pad is driven with `uio_out` while its `uio_oe` bit is 1 and
let go (`1'bz`) while it is 0, and `uio_in` is the pin. Write the `1'bz` in
the top module: an FPGA has three-state drivers only at its pins.

**The bridge.** Its own section, next.

**Pmod host.** A choice between two sources for three signals, and one more
reset cause. `host_miso` carries output 7 always.

**The PHY's clock.** `eth_ref_clk` toggles on every rising edge of the
chip's clock: 25 MHz.

**LEDs.** Yours to choose, and no test looks at them. A suggestion that
pays off the first evening with the board: one LED blinking about once a
second from a counter on the chip's clock, one that is on while `rst_n` is
high, one that stays on for a tenth of a second after each byte from the
PC, one that does the same after each frame on the host port.

## The bridge

The serial port runs at 1,000,000 baud, eight data bits, no parity, one
stop bit, least significant bit first: 50 chip clocks per bit, exactly.
The FT2232 makes that rate exactly too.

A command is three bytes from the PC: one frame for the host port, most
significant byte first, so the first byte holds `cmd`, `eng` and `reg` and
the other two the data (`docs/isa-v0.md`, "Host port"). The bridge sends the
frame to the chip and sends back the three bytes the chip answered: the ID
`0x6D`, the status byte and the head of the RX FIFO.

| PC sends | Meaning | PC receives |
|---|---|---|
| `00 00 00` | STATUS, engine 0 | `6D 10 00` after a reset |
| `45 00 00` | CFG PTR = 0, engine 0 | `6D 10 00` |
| `60 00 55` | PUSH `0x55`, engine 0 | `6D 10 00` |

On the chip's side the bridge is an SPI host, and the port's rules are in
`docs/isa-v0.md` ("Electrical rules") and `docs/isa-v1.md` ("Host port
timing in core clocks"). In chip clocks, at the chip's inputs:

| Rule | Clocks |
|---|---|
| CS low before the first rising edge of SCK | 4 or more |
| SCK high | 4 or more |
| SCK low | 4 or more |
| Rising edges of SCK in a frame | exactly 24 |
| CS low after the 24th rising edge | 4 or more |
| CS high between two frames | 4 or more |
| MOSI steady around a rising edge of SCK | from 1 before to 1 after |
| While CS is high, and for 8 clocks after `rst_n` rises | SCK low, CS high |

The chip changes MISO two clocks after the clock edge that first sees SCK
low. Every chip test in `test/` uses 8 clocks high and 8 low. A planning
copy read every reply right with 8 and with 4, taking MISO in the clock in
which it raised SCK. With 3 the reply came back one bit late: `26` where
`4D` belongs. That was the chip with the ID `0x4D`; one bit late, `6D`
reads `36`.

**More than one command.** The PC does not wait for a reply before it sends
the next command. The driver sends up to 64 commands in one go and then
reads all the replies. So a command arrives while the reply to the one
before is still going out: its three bytes take 1,500 clocks to arrive, and
the reply takes 1,500 clocks to send plus the time of the frame. The bridge
has to take 64 commands with no gap between any two bytes, from a PC whose
bit clock is up to 0.5 % fast or slow, and send 64 right replies in order.
More than 64 in a row is not asked for.

**Break.** A break is the serial line held low for much longer than a byte.
It is the PC's reset button and the way out of any confusion about where a
command starts:

- The line low for 50,000 clocks (1 ms) or more is a break. The line low
  for 500 clocks or fewer is not: a byte `0x00` holds it low for 450.
  Where you draw the line between is your choice.
- A break resets the chip, as the button does, and the bridge with it: a
  command that was half received is forgotten, and nothing is sent.
  `rst_n` stays low until at least 64 clocks after the line is high again.
- 5,000 clocks (100 us) after the line went high, a command gets its reply.

The driver starts every session with a break, so the bridge needs no other
way to find the start of a command.

**Odds and ends.** The receiver takes a byte from a PC that is up to 2 %
fast or slow. A reply starts within 1,000 clocks of the end of its command's
last stop bit, unless an earlier reply is still going out. Reply bits are 50
clocks long. Nothing is ever sent that is not a reply.

## What you have to work with

- An FPGA register can be given its value at configuration:
  `reg q = 1'b0;`. Vivado honours that, and so does the simulator. The
  chip's RTL has none of these, rightly: an ASIC powers up in no particular
  state. In the wrapper they are how a clock divider and a reset counter
  start with no reset to start them. A register with no initial value and
  no reset is X in simulation, and X toggled is still X.
- Vivado turns `assign pin = oe ? level : 1'bz;` on a top-level `inout`
  port into a three-state pin buffer by itself. Reading the same port gives
  the pin's level.
- Vivado knows `CLK100MHZ` is a clock only when the constraints file says
  so, and it does not follow a clock through a flip-flop: it has to be told
  about your 50 MHz clock too (see below).
- The chip's program memories are four macros of the ASIC process, 256 words
  of 16 bits for each engine, which an FPGA does not have. Without a file that
  stands in for them the build has no program memory;
  `docs/arty-memory-brief.md` is about that file. They are read with a clock,
  so Vivado can use block RAM for them. Engine 0's second copy of 32 words has
  no reset and is read without a clock: that one fits the lookup tables
  themselves ("LUT as Distributed RAM" in the utilization report).
- Vivado 2026.2 has built the wrapper once, around the chip of 12-28, which
  had 64 words for each engine and no macro (`docs/decisions.md`, 12-28-2026).
  It took 2,466 of the 63,400 lookup tables, 88 of them as distributed RAM,
  2,015 flip-flops and no block RAM. Timing was met at 50 MHz: the worst setup
  slack on that clock was 9.880 ns of 20, the worst hold slack 0.024 ns.
- No build of the chip with macros is on record. Its timing report will be the
  first evidence that 50 MHz holds for that chip on this FPGA.
- Your UART programs are the closest thing you have written to the bridge's
  two halves: a start bit, eight bits at a fixed spacing, a stop bit. This
  time the counter is yours too.

## Requirements

1. Files `fpga/arty_top.v`, `fpga/arty.xdc` and `fpga/build.tcl`. Top module
   `arty_top` with exactly the ports of the table, no parameters that have
   to be set, and the chip instance named `chip`. Nothing under `src/`
   changes.
2. The chip's clock rises on every second rising edge of `CLK100MHZ`, from
   the start, through a `BUFG`.
3. `rst_n` as the reset block says, for all four causes.
4. A command gets its reply, byte for byte what the chip sent, for every
   kind of frame, starting within 1,000 clocks as the bridge section says.
5. The eight rules of the host port table hold in every frame.
6. 64 commands back to back give 64 right replies, with the PC's bit clock
   exact, 0.5 % fast and 0.5 % slow.
7. A single command from a PC 2 % fast or 2 % slow gets its reply.
8. The break rules: the two limits, the reset, the forgotten half command,
   silence, and a reply 100 us later.
9. Every chip pin is where the two pin tables say, in both positions of
   every switch, and `jd` shows outputs 0 to 6 always.
10. A pad that is let go is not driven by the wrapper, and a pad's level
    reaches `uio_in`.
11. `eth_ref_clk` is 25 MHz, `eth_rstn` follows `rst_n`, `qspi_wp_n` and
    `qspi_hold_n` are 1, and the parked levels of the switch section hold
    while a switch is down.
12. While `sw[0]` is up or `sw[3]` is up, the bridge does what that switch's
    paragraph says.

## The constraints file

Digilent's pin file is the pattern: one `set_property` line per pin with
`PACKAGE_PIN` and `IOSTANDARD LVCMOS33`. Copy its lines for the ports that
have its names, and write the rest from the table. Then:

- `create_clock` for `CLK100MHZ`, period 10 ns.
- `create_generated_clock` for the 50 MHz clock: its source is the
  `CLK100MHZ` port, it is divided by 2, and it sits on the output pin of
  your toggling flip-flop. Vivado's name for that pin comes from your
  register's name. Without this line Vivado reports timing as met, because
  it checked almost nothing.
- Pull-ups (`PULLUP true`) on `ja[*]`, `jc[*]`, `host_cs_n`, `host_rst_n`
  and `eth_mdio`, so that a pin with nothing on it reads 1. SWDIO, MDIO and
  an idle UART line all want that. For I2C use real 4.7 k resistors as
  well: the FPGA's own pull-ups are weak and loosely specified.
- `set_property CFGBVS VCCO [current_design]` and
  `set_property CONFIG_VOLTAGE 3.3 [current_design]`, which tell Vivado
  what the board's configuration pins run on and silence a check.

No timing is given for the pins themselves. Be ready to say why that is
right here, in one sentence, because Vivado will list every pin under "no
input delay" and "no output delay".

## The build script

Vivado can run without its project files: a Tcl script reads the sources,
and each step is one command. That keeps the build in the repository as
text. The commands, in order: `read_verilog` (the files of `src/` and
yours), `read_xdc`, `synth_design` (with `-top` and `-part`), `opt_design`,
`place_design`, `route_design`, then `report_utilization`,
`report_timing_summary`, `check_timing`, `report_io` and `report_drc`, each
to a file, and `write_bitstream`. Everything the script writes goes into
`fpga/build/`, and `.gitignore` gets a line for it. Run it with
`vivado -mode batch -source build.tcl` from `fpga/`.

The script of 12-28 reads every `.v` file of `src/` and of `fpga/` only
`arty_top.v`. For today's chip that is wrong in two places. `src/sram_bb.v` is
new since then and declares the chip's macros as empty modules, and the file
that stands in for them has to be read too. `docs/arty-memory-brief.md`, "On the
board", says more about both.

Vivado's free edition covers this FPGA: the reference manual says no
licence is required. Not checked: whether Vivado on Windows reads sources
straight from the WSL checkout. If it does not, a second clone on the
Windows side that only ever pulls is the simple way out.

## A question to start from

Draw one command on a time line in clocks, from the start bit of its first
byte to the stop bit of the last reply byte. Then draw a second command
right behind the first, with no gap, underneath. For every register you
plan to have, mark from when to when it holds something that is still
needed. Where do two things want the same register at once? What is the
smallest thing that fixes it, and how many commands in a row does your
answer survive when the PC is 0.5 % fast?

And one for the constraints: after the build, how would you prove from the
reports that Vivado checked the paths inside the chip at 20 ns, and did not
just say "met"?

## Count before you run

| Time | Clocks | Needs |
|---|---|---|
| One serial bit | | 50 |
| Falling edge of a start bit to the sample of data bit 0 | | |
| CS low to the first rising edge of SCK | | 4 or more |
| SCK high | | 4 or more |
| SCK low | | 4 or more |
| The 24th rising edge to CS high | | 4 or more |
| CS high to the next CS low, the shortest it can be | | 4 or more |
| The clock in which you take MISO, counted from SCK going low | | |
| A whole frame, CS low to CS high | | |
| Third stop bit in to first reply bit out, nothing else going on | | 1,000 or fewer |
| Your break limit | | over 500, 50,000 or under |
| `rst_n` low after configuration | | 64 or more |

| With the PC 0.5 % fast | |
|---|---|
| Clocks the replies fall behind per command | |
| Clocks of slack before a command would be lost | |
| Commands in a row that survive | 64 or more |

## Check your work

In simulation, from `test/`:

```
make UNIT=arty
```

The bench puts your wrapper, with the real chip inside it, on a simulated
board: a 100 MHz clock, a PC on the serial pins, pull-ups on the pads, an
SPI flash that knows its ID, a PHY on the management pins. The PC side is
the same Python driver that will talk to the real board, so what works here
has run byte for byte the way it will run on the desk. The tests are in
`test/test_arty.py`, in groups that come in the order to build in. A test's
name begins with its group:

- `g1_` the clock and the reset after configuration, the button;
- `g2_` the chip's ID through the bridge, then each kind of frame;
- `g3_` the host port's eight rules, measured at the chip's inputs;
- `g4_` 64 commands back to back at the three bit rates, and one command at
  2 % off;
- `g5_` the break: a `0x00` byte is not one, 1 ms is, a half command is
  forgotten;
- `g6_` every pin, with small programs that set and read them through the
  host, all switches down;
- `g7_` the switches: every pin in all sixteen positions, a UART byte to
  the PC and back with `sw[0]`, the flash's ID with `sw[1]`, the PHY's ID
  with `sw[2]`, a host on JB with `sw[3]`;
- `g8_` a session as you will run it: a break, the ID, `uart_tx.s` to
  `jd[0]`, a wire from there to `jc[1]`.

While you build one part, run its group alone:

```
make UNIT=arty COCOTB_TEST_FILTER=g1_
```

The eight rules are watched in every frame of every group, and from `g6_`
on so is every pin. A test that fails names the requirement, what was
expected and what came. The waveforms of the last run are in
`test/tb_arty.fst`.

`fpga/arty_top.v` is there since 12-28, and all 31 pass. Without the file they
report "skipped". Until the memory file is there the bench uses IHP's model of
the macro, so a pass says nothing about the memory on the board.

Then Vivado. In the reports of `fpga/build/`:

- timing summary: the worst slack of the 50 MHz clock is positive, and the
  number of endpoints it covers is in the thousands;
- `check_timing`: no register without a clock;
- utilization: lookup tables, flip-flops, distributed RAM, and the program
  memories, as `docs/arty-memory-brief.md` says under "What to expect";
- `report_io`: every port on the pin the table gives it;
- DRC: no error, and you can say what each warning is.

## On the board

The steps are commands, run from the root of the repository. NAME is the
board's serial port, `COM5` or `/dev/ttyUSB1` for example. STEP is
`identify`, `echo`, `flash`, `phy` or, for the wire of step 3, `wire`. The
converter of step 3 has no command yet.

```
python -m mockingbird.board --port NAME STEP
```

Each says which switches and wires it needs, waits for Enter, and prints
whether the board did what it should, the bytes that came back and one
sentence. They are the functions that `g7_` and `g8_` run in simulation.
`docs/host-driver.md` has the rest.

Step 1, all switches down, nothing on the Pmods: load the bitstream, run
`identify`, the driver's check of the ID. Then `echo`, the UART programs
with `sw[0]` up and a terminal at 115200 baud: the command is the terminal,
and it says when to push the switch.

Step 2: `flash`, the flash's ID with `sw[1]`, and `phy`, the PHY's ID with
`sw[2]`. The flash may hold the FPGA's configuration. Reading its ID
changes nothing, and the driver sends no command that writes or erases. If
the ID is wrong, `--clkdiv 3` before `flash` slows the flash's clock down.

Step 3 is devices on the Pmods, with what you have: the AD7091R-5
converter from your parts kit as an I2C target on `ja[0]` (SDA) and `ja[1]`
(SCL), with two 4.7 k resistors to 3.3 V, and a wire from `jd[0]` to
`jc[1]` for UART through the host. When the logic analyzer is there, put it
on JD and JA and let sigrok decode the captures: the same decoders the chip
tests use in simulation, now on real wires. When the Pico 2 is there, it
goes on JB with `sw[3]` up, at 3.3 V, with its ground on JB pin 5.

## If you get stuck

Read this only after a real attempt.

A receiver that waits for the line to fall, then half a bit, then looks
every 50 clocks, is looking at the middle of every bit.

Everything X in the waveform from the first clock on: a register that
nothing ever gave a value.

`36` where `6D` should be is `6D` one bit late.

A reply and a new command do not need the same shift register.

Vivado: "timing met" with a handful of endpoints means the 50 MHz clock has
no name. An error about an unspecified I/O standard or an unplaced port
means a port with no line in the constraints file.

## Afterwards

Note for `docs/decisions.md` and the write-up: the lookup tables, flip-flops
and distributed RAMs Vivado used, the worst slack at 50 MHz, the length of
your frame in clocks, your break limit, how many commands in a row your
bridge survives, and what was awkward. And once the board has run: which
program met which real device, at what rate, and anything the board showed
that simulation had not.
