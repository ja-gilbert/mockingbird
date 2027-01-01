<!---

This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

Mockingbird is a small reprogrammable protocol engine. A host loads a short
program over SPI, and the engine then drives and samples the pins with
clock-exact timing. A new protocol is a new program, not new hardware. The
programs in `programs/` make the same chip a UART transmitter, a UART
receiver, an SPI master and an I2C master with clock stretching.

**Blocks**

- **Host port.** A fixed SPI slave (mode 0, 24-bit frames) on `ui[5..7]` and
  `uo[7]`. It loads programs, writes configuration, pushes bytes for the
  engine to send, pops bytes the engine received, and returns a status byte
  in every frame.
- **Engines.** Four, all alike, which run at the same time. Each executes one
  16-bit instruction per tick. A tick is the clock divided by a 16-bit CLKDIV.
  State: an 8-bit program counter, two 8-bit scratch registers X and Y, an
  output shift register OSR, an input shift register ISR and a 32-bit CRC
  register.
- **Program memory.** 256 words of 16 bits for each engine, written by the
  host.
- **FIFOs.** Sixteen bytes each way between the host and each engine.
- **Frame memory.** A queue of 8,192 bytes in one memory macro, beside the
  engines. The host fills it and it feeds one engine's transmit FIFO, or it
  records one engine's receive FIFO and the host reads it later, so a frame
  far longer than a FIFO needs no host frame while it is on the wire.
- **Line unit.** One, beside engine 0, on `uio[0]` and `uio[1]`: the bit
  clock, receiver and sender of a USB line. It finds the start of a packet,
  takes the stuffed bits out and gives the program one byte at a time, and it
  sends a program's bytes with stuffing and the end of the packet. Full speed
  needs a 48 MHz clock; low speed works at the chip's 50 MHz.
- **Links.** An engine's transmit FIFO can be fed from the receive FIFO of any
  engine, so programs on two engines work on one stream without the host.
- **Pin registers.** The engines share the pins. Each reads all 16 inputs
  through two-flop synchronizers and can write output levels on `uo[0..6]` and
  `uio[0..7]`, and the direction of each `uio` pin. If two write the same pin
  in the same clock, the higher-numbered engine wins. Open-drain signalling, as
  I2C needs, is level 0 with the direction bit toggled.

**Instructions.** Every instruction but the far jump is `op[4] delay[4]
arg[8]`. The delay field adds 0 to 15 idle ticks after the instruction, which
is how a program sets bit times without spending extra words.

| Instruction | What it does |
|---|---|
| `JMP cond, label` | Jump always, on X or Y zero, on X or Y nonzero with decrement, on X != Y, or on an input pin, to a word of the same page of 32 |
| `JMPF cond, label` | The same jump to any word of the memory, with no delay field |
| `WAIT PIN p, level` | Stall until an input pin has that level. With a third word, `LIMIT`, for X ticks at most: X counts down while it stalls |
| `IN PIN p, n` | Shift n pins into ISR |
| `OUT PIN/DIR p, n` | Shift n bits of OSR onto pin levels or pin directions |
| `PUSH` | ISR to the RX FIFO for the host |
| `PULL` | Next host byte from the TX FIFO into OSR |
| `MOV dst, src` | Copy between X, Y, ISR and OSR, optionally inverted or bit-reversed; a byte of the CRC register can be the source |
| `SET X/Y, n` | Load a constant |
| `SETP PIN/DIR p, v` | Set one pin level or direction |
| `CRC src` | Take one bit into the CRC register: the next bit to send, the last bit received or an input pin. `CRC ZEROS` and `CRC ONES` load it, `CRC SWAP` exchanges its halves. The polynomial, of up to 32 bits, is in two config registers |
| `CRCB OSR/ISR` | Take a whole byte into the CRC register, over eight ticks |
| `RECV label` | The next byte from the line unit into ISR, or a jump to the label when the packet has ended |
| `SEND` | OSR to the line unit, which sends it |

Only five things stall the engine: a WAIT whose pin is not there yet, a
PULL with nothing to send, a PUSH with the RX FIFO full, a RECV with nothing
from the line and a SEND while the line unit still holds a byte. Everything
else takes exactly one tick, but CRCB, which takes eight, so a program's
timing can be counted by hand. The
full specification is `docs/isa-v0.md` with the changes in `docs/isa-v1.md`,
both in the repository.

## How to test

Give the chip a 50 MHz clock. Start the clock first, then hold `rst_n` low
for a few clocks. Connect an SPI master as the host: CS on `ui[5]`, SCK on
`ui[6]`, MOSI on `ui[7]`, MISO on `uo[7]`. Use mode 0, MSB first, with SCK
high for at least 4 chip clocks and low for at least 4, which is the chip's
limit. On a board keep SCK low for 8 chip clocks or more, so that each reply
bit reaches the host before the host reads it. Load the program again each
time the project is selected: program memory is not kept while the project
is deselected, and reset does not clear it.

Each frame is 24 bits: `cmd[3] engine[2] reg[3] data[16]`. The reply is the
ID byte `0x6D`, a status byte and the byte at the head of the RX FIFO.
Command 5 returns a program word after the ID, and command 7, which works
the frame memory, the memory's state or an engine's program counter.

**Check the link.** Send `000000`. The reply is `6D 10 00`: the ID, a status
of "TX FIFO empty", and no received data.

**Send a UART byte.** These frames load `programs/uart_tx.s`, queue the byte
`0x55` and start the engine. The byte leaves on `uo[0]` as 8N1 at 115200
baud.

| Frame | Meaning |
|---|---|
| `450000` | load pointer = 0 |
| `208040 205080 208600 207007 203001 200644 208540 200001` | the eight program words |
| `430001` | shift direction: LSB first |
| `400036` | CLKDIV = 54, eight ticks per bit |
| `410002` | clear the engine |
| `600055` | push the byte `0x55` |
| `410001` | run |

A later `000000` frame replies `6D 1C 00`: running, waiting for the next
byte, TX FIFO empty. Push more bytes at any time. A push is accepted when
the status byte in its own reply has bit 1 (TX full) clear.

**Other protocols.** Assemble any program in `programs/` with
`python -m mockingbird.asm --hex programs/<name>.s` and load its words the
same way. `uart_rx.s` receives on `ui[1]`; pop received bytes with frame
`800000`, valid when status bit 0 is set. `spi_master.s` uses `uo[2..4]` for
CS, SCK and MOSI and `ui[0]` for MISO. `i2c_master.s` uses `uio[0]` for SDA
and `uio[1]` for SCL. All programs are written for a 50 MHz clock but two:
`eth_tx.s` and `eth_rx.s` need 60 MHz. The chip is constrained and signed off
at 50, and nothing has run at 60 yet at gate level or on a board.

**Simulation.** `cd test && make` runs every protocol above through the host
port in cocotb and checks the pins against a clock-accurate Python model and
against independent protocol decoders. `make UNIT=eeprom` in the same folder
runs the two I2C programs against Microchip's Verilog model of the 24LC256
EEPROM. That file is not in the repository: put it at
`test/vendor/24LC256.v`. Without it those tests are skipped.

## External hardware

- An SPI master to act as the host: a microcontroller or a USB to SPI adapter.
- For I2C: pull-up resistors on SDA and SCL, as on any I2C bus.
- Optional, to see the protocols work: a USB to UART adapter, an SPI or I2C
  device, a logic analyzer.
- For a USB line on the line unit: the receiver reads the two lines each
  for itself, and it does not read every line that the USB standard lets a
  receiver be given. `docs/isa-v1.md`, "Line unit", the point "Which lines
  are received", says which.

The competition page asks for pull-ups, transceivers and level shifting to go
on a Pmod. The table lists what the lines of each protocol in `programs/`
need there. The pins of the demo board are 3.3 V, so a part at any other
voltage needs a level shifter.

| Protocol | Lines | What a line needs | Normal voltage | On the demo board |
|---|---|---|---|---|
| UART | TX, RX | nothing | not defined at logic level | direct to 3.3 V logic; RS-232 not checked |
| SPI | CS, SCK, MOSI, MISO | nothing | the device's supply | direct to a 3.3 V device |
| I2C | SDA, SCL | a pull-up on each, 967 ohm or more at 3.3 V | the supply of the pull-ups | pull-ups to 3.3 V; a level shifter for a 5 V device |
| CAN | TX, RX | not checked: a transceiver between the two pins and the bus, TX to its TXD and RX from its RXD. TX is not driven before the program starts, so TXD needs a pull-up; whether a transceiver has one inside is in its data sheet | not checked | not checked |
| Low-speed USB | D+, D- | not checked: the two pads to the two lines. The pads' edges are faster than the 75 to 300 ns of a low-speed driver, and a device is marked by 1.5 k from D- to 3.3 V; what else a port needs is in the standard | not checked | not checked |
| DMX512, Modbus RTU | TX, DE | not checked: an RS-485 transceiver between the pins and the bus, TX to its driver input and DE to its driver enable, and the bus's termination | not checked | not checked |
| LIN | TX | not checked: a LIN transceiver; the bus is one wire at the battery's voltage | not checked | not checked |
| LIN slave, LIN listener | TX and RX; RX alone for the listener | not checked: a LIN transceiver, as for the master | not checked | not checked |
| MIDI | TX, RX | not checked: MIDI is a current loop, with an opto-isolator at every input | not checked | not checked |
| I2S | SCK, WS, SD | not checked: direct to a DAC or amplifier with 3.3 V inputs that needs no master clock | not checked | not checked |
| NEC infrared | IR, and a second pad left open | not checked: a transistor and a resistor between the pin and an infrared LED; the pin is high for on | not checked | not checked |
| AM2302 (DHT22) | DATA | not checked: a pull-up to the sensor's supply, which can be 3.3 V | not checked | not checked |
| Pulse width (HC-SR04) | TRIG, ECHO | not checked: the ranger runs on 5 V, so its echo needs a divider or a level shifter before the pin | not checked | not checked |
| MAX7219, 74HC595, WS2801, APA102 | CS, SCK, MOSI | not checked: a 74HC595 at 3.3 V direct; a MAX7219 and an APA102 run on 5 V and want a level shifter | not checked | not checked |
| PWM | one pin | not checked: a resistor and an LED, or a transistor or driver for anything that draws more than the pin gives | not checked | not checked |
| Servo | one pin | not checked: the servo's own supply, 5 V as a rule, with its ground joined to the board's; whether its signal input takes 3.3 V is in its data sheet | not checked | not checked |
| Stepper | STEP, DIR | not checked: a driver such as an A4988 or a DRV8825 between the pins and the motor | not checked | not checked |
| Wiegand | D0, D1 | not checked: a pull-up on each line; a reader's lines are 5 V as a rule, so a divider or a level shifter before a receiving pin | not checked | not checked |
| DALI | TX | not checked: a DALI interface circuit between the pin and the bus, which is 16 V and current-limited; one that inverts wants the levels the other way round | not checked | not checked |
| NEC infrared receiver | IR | not checked: an infrared receiver module for 38 kHz, whose output is low during a burst; modules for 5 V want a divider or a level shifter | not checked | not checked |
| Incremental encoder | A, B | not checked: a pull-up on each line for an encoder with open outputs or contacts | not checked | not checked |
| DMX512 receiver | RX | not checked: an RS-485 transceiver between the bus and the pin, its receiver output to RX, and the bus's termination | not checked | not checked |
| Microwire (93C46) | CS, SK, DI, DO | not checked: a pull-up on DO, which the part lets go while CS is low | not checked | not checked |
| PDM microphone | CLK, DAT | not checked: the microphone's select pin to ground, so that it drives DAT while CLK is low | not checked | not checked |
| HX711 | SCK, DOUT | not checked: an HX711 board on the supply of the pins; one on 5 V wants a divider or a level shifter on DOUT | not checked | not checked |
| Gamepad (NES, SNES, 4021) | LATCH, CLK, DATA | not checked: a pad on 5 V wants a divider or a level shifter on DATA; a 74HC165 wants an inverter on LATCH | not checked | not checked |
| Infrared remote (RC-5, RC-6, SIRC) | IR, a bidirectional pad | not checked: a transistor and a resistor between the pin and an infrared LED, and a pull-down at the transistor's input; the pin is high for on and not driven for off | not checked | not checked |
| DALI with answers | TX and RX | not checked: a DALI interface circuit with both directions between the pins and the bus; RX is the bus's level, with the chip's own frames on it | not checked | not checked |
| RC-5 infrared receiver | RX | not checked: an infrared receiver module for 36 kHz, whose output is low during a burst; modules for 5 V want a divider or a level shifter | not checked | not checked |
| USB Power Delivery packets, in part | TX and RX | not checked: a driver of 0 to 1.125 V with slow edges and a comparator between the pins and the CC line; TX on a bidirectional pad | not checked | not checked |
| Qi power receiver's packets, in part | TX or RX | not checked: a switch that loads the receiver's coil, or an envelope detector at the transmitter's; TX on a bidirectional pad | not checked | not checked |
| HDMI CEC | CEC, a bidirectional pad | not checked: the bus's pull-up to 3.3 V, which a TV has; the pad only pulls low | not checked | not checked |
| Centronics printer port | D0 to D7 on the eight bidirectional pads, STROBE, BUSY | not checked: a printer on 5 V wants a divider or a level shifter on BUSY | not checked | not checked |
| SPI flash, AVR programming | as SPI; an AVR's RESET on CS | not checked: an AVR on 5 V wants level shifters | not checked | not checked |
| I2S microphone | SCK, WS, SD | not checked: a pull-down on SD | not checked | not checked |
| Input capture (SENT, radio control, tachometer) | SIG | not checked: a line on 5 V wants a divider or a level shifter | not checked | not checked |
| HD44780 character display | D4 to D7, RS, E | not checked: the display's R/W tied low; its supply and contrast | not checked | not checked |
| JTAG | TCK, TMS, TDI, TDO | not checked | not checked | not checked |
| Manchester, 10BASE-T | TX, RX; TD and EN, or TP for link pulses alone | not checked: the programs make and read logic levels; a 10BASE-T port needs a line driver with an enable, a line receiver whose output is low while the line is idle, a transformer, and for frames a chip clock of 60 MHz that is right within 100 ppm, where the chip is signed off at 50 | not checked | not checked |
| MDIO | MDC, MDIO | a pull-up on MDIO, 2.2 kohm for one PHY | the PHY's I/O supply | direct to a PHY with 3.3 V I/O |
| PS/2 | Clock, Data | a pull-up on each to 5 V, no value given | 5 V | a level shifter on both lines |
| SWD | SWCLK, SWDIO | a 100 kohm pull-up on SWDIO at the target | the target's supply | direct to a 3.3 V target |
| WS2812 | DIN | nothing | 5 V | a level shifter to the LED supply |

The documents these come from:

- I2C: NXP, UM10204 Rev. 7.0, "I2C-bus specification and user manual",
  sections 3.1.1, 3.1.2 and 7.1 and Tables 10 and 11. A 1 is 0.7 of the bus
  supply or more. The pull-up is no smaller than a device can pull to 0.4 V
  with 3 mA, which is (3.3 V - 0.4 V) / 3 mA = 967 ohm at 3.3 V. It is no
  larger than the rise time allows, 1000 ns in standard mode and 300 ns in
  fast mode: the rise time is 0.8473 x pull-up x bus capacitance.
- MDIO: Texas Instruments, DP83825I data sheet (SNLS638C), for that PHY
  alone: a 2.2 kohm pull-up on MDIO and an I/O supply of 3.3 V or 1.8 V.
  IEEE 802.3 clause 22, which defines the bus, was not checked.
- PS/2: IBM, "Personal System/2 Hardware Interface Technical Reference -
  Common Interfaces", chapter "Keyboard/Auxiliary Device Controller"
  (September 1991), "Signals": open-collector drivers pulled to 5 V through
  a pull-up resistor, and 5 V for the device on the connector. `ps2_rx.s`,
  `ps2_rx_parity.s` and `ps2_rx_timeout.s` only read the two lines.
  `ps2_tx.s` pulls them low through two bidirectional pads and never drives
  them high.
- SWD: Arm, "Arm Debug Interface Architecture Specification ADIv5.0 to
  ADIv5.2" (IHI 0031G), section B4.3.2. The specification gives no voltage.
- WS2812: Worldsemi's first WS2812B data sheet: a supply of 3.5 to 5.3 V,
  and a 1 at DIN is 0.7 of the supply or more, which is 3.5 V at 5 V. The
  WS2812B-V5 data sheet gives 2.7 V at a 5 V supply and the WS2812B-V5/W
  data sheet 0.63 of the supply, so check the data sheet of the part before
  leaving the level shifter out.
- JTAG: IEEE 1149.1, which defines the bus, was not checked.
- UART and SPI: no document defines their levels. RS-232 was not checked.
