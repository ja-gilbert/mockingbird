# Flexibility probe of the version 0 chip

Started 2026-11-23. The question: which protocols on the competition page fit
the chip as it is, and where does it fall short? Nothing under `src/` changed
for this probe and it proposes no version 1 design. It only records what fits,
what does not, and why.

*Note, 2026-12-17.* This page stays as measured on the version 0 chip. The
chip has changed since in resources that the table "What the chip gives"
lists, among them the 256 words of program memory (64 on the day of this
note) and 16-byte FIFOs (gaps C and A). `docs/isa-v1.md` has the changes. The
figures on this page have not been measured again.

*Note, 2026-12-18.* Rows 16 (I2C target) and 17 (MDIO) were added on the
version 1 chip. Claude wrote their programs and tests at my request; see
docs/ai-use.md.

*Note, 2026-12-21.* Row 8 (SWD) was judged on paper here. It now has a
program on the version 1 chip, written by hand from a brief by Claude, with
tests by Claude; see docs/ai-use.md.

*Note, 2026-12-22.* Rows 7 (JTAG) and 9 (PS/2) each rested on one test in the
model. Their programs, written by Claude for this probe, now have tests by
Claude on the version 1 chip, and the figures in their notes were measured
there; see docs/ai-use.md.

*Note, 2026-12-23.* On 12-22 a timing job by Claude measured every program
against its published limits, in the Python model: ideal edges unless a note
says otherwise, and no real part on the pins. Rows 3, 4, 5, 6, 14 and 16 said a
little more than it measured. They and their notes now carry its figures:
what the SPI controllers leave a device at CLKDIV 1, the lead CS needs at the
SPI target, which datasheet the WS2812 program meets and where it misses two
others, which I2C divider holds on a slowly rising bus, and what spikes do to
the I2C target on a 400 kHz bus. Claude wrote the changes; see docs/ai-use.md.

*Note, 2026-12-23.* Row 15 (1-Wire) was judged on paper here. It now has a
program on the version 1 chip, written by hand from a brief by Claude, with
tests by Claude; see docs/ai-use.md.

*Note, 2026-12-25.* Row 2 (UART at 460800 and 921600 baud) rested on one test
that edits the shipped programs as text. It now has two programs on the
version 1 chip, written by hand from a brief by Claude, with tests by Claude,
and its note carries the window of senders the receiver was measured to
follow; see docs/ai-use.md.

*Note, 2026-12-27.* Gap B said the chip has no operation on a data bit, and
rows 9, 11, 12 and 13 leaned on it. That was too strong. No instruction tests
a data bit, but a program can branch on one: JMP PIN on a bit that is on a
pin, and four instructions on the bit that OSR sends next (note 18). Row 9
now has a second program, which checks the parity bit and the stop bit, and
the new row 18 is a UART transmitter that makes its own parity bit. Gap B and
the sentences of notes 9, 11, 12 and 13 that rested on it now say what is
shown and what is not: the verdicts of rows 11, 12 and 13 stand. Claude found
this and wrote both programs and their tests at my request; see
docs/ai-use.md.

*Note, 2026-12-27, later.* Row 10 (PS/2 host to device) and the link pulse of
row 13 were judged on paper here. Both now have programs on the version 1 chip,
and so do two new rows: 19, a UART receiver that checks the parity bit, and 20,
Manchester coding in the engine, which gap B listed as not tried. The verdict
of row 13 stands. Claude wrote the five programs and their tests at my request;
see docs/ai-use.md.

*Note, 2026-12-27, CAN.* Row 11 was judged on paper here as not fitting as a
bus node. That stands: nothing on the chip computes the CRC or acknowledges a
frame. But a transmitter that stuffs, arbitrates and reads the ACK slot, and a
listener, now run on the version 1 chip, with the CRC left to the host. Claude
wrote the two programs and their tests at my request; see docs/ai-use.md.

*Note, 2026-12-27, low-speed USB.* Row 12 was judged on paper here as not
fitting. As a device or a host that stands: the CRCs are the host's and no
program can answer a packet in time. But a transmitter that does the NRZI
coding, the stuffing and the end of packet, and a listener that syncs on every
edge, now run on the version 1 chip. Claude wrote the two programs and their
tests at my request; see docs/ai-use.md.

*Note, 2026-12-27, framed UART.* Four rows are new, 21 to 24, for buses that
are a UART with something around it: DMX512, Modbus RTU on RS-485, the frames
of a LIN master, and MIDI. The first three are one new program of 25 words that
sends a break and holds a driver-enable pin; MIDI is the shipped UART programs
at another CLKDIV, with no new program. Each is the sending side or the bytes
only, as its note says. Claude wrote the program and the tests at my request;
see docs/ai-use.md.

*Note, 2026-12-27, sound and infrared.* Two more rows are new: 25, an I2S
transmitter for a DAC, and 26, a transmitter for the NEC infrared remote
control protocol, which makes its own 38 kHz carrier. Each is one program in
one page and the sending side only. Claude wrote the two programs and their
tests at my request; see docs/ai-use.md.

*Note, 2026-12-27, sensors and SPI devices.* Three more rows are new: 27, a
reader for the AM2302 (DHT22) humidity and temperature sensor; 28, a pulse
width meter for an ultrasonic ranger such as the HC-SR04; and 29, four common
SPI devices on the controller of row 3 with no new program. The sensors and
devices are simulated. Claude wrote the two programs and all the tests at my
request; see docs/ai-use.md.

*Note, 2026-12-27, motors and lights.* Three more rows are new: 30, PWM with
256 levels; 31, the pulses of a hobby servo; and 32, step and direction pulses
for a stepper motor driver. None of them is a bus: each makes a waveform from a
byte and keeps making it. Claude wrote the three programs and their tests at my
request; see docs/ai-use.md.

*Note, 2026-12-27, buildings.* Two more rows are new: 33, Wiegand, the two
lines between a card reader and a door controller, with a program for each
side; and 34, the forward frames of DALI, the lighting bus. Claude wrote the
three programs and their tests at my request; see docs/ai-use.md.

*Note, 2026-12-27, receiving.* Two more rows are new: 35, a receiver for the
NEC infrared protocol of row 26, behind a receiver module; and 36, a decoder
that keeps the position of an incremental encoder. Claude wrote the two
programs and their tests at my request; see docs/ai-use.md.

*Note, 2026-12-27, parts.* Four more rows are new: 37, a receiver for the
DMX512 of row 21; 38, a Microwire controller for the 93C46 family of serial
EEPROMs; 39, a reader for PDM microphones; and 40, a reader for the HX711, the
converter of load cells. Claude wrote the four programs and their tests at my
request; see docs/ai-use.md.

*Note, 2026-12-27, ports.* Four more rows are new: 41, a reader for NES and
SNES gamepads and chains of shift registers; 42, a transmitter for infrared
remote controls whose frames are made of units, RC-5, RC-6 and Sony's; 43, an
initiator for HDMI CEC; and 44, a Centronics printer port. Claude wrote the
four programs and their tests at my request; see docs/ai-use.md.

*Note, 2026-12-27, meters.* Four more rows are new: 45, a serial flash and an
AVR in programming mode on the shipped SPI controller, with no new program; 46,
a reader for I2S microphones; 47, input capture, the lengths of a line's low
and high phases, for SENT sensors, radio control receivers and tachometers; and
48, a character display with an HD44780. Claude wrote the three programs and
all the tests at my request; see docs/ai-use.md.

*Note, 2026-12-27, LIN slaves.* Two more rows are new: 49, a LIN slave that
answers the header of its frame; and 50, a LIN listener that reads the response
of a frame. With the master of row 23 they are both ends of a LIN bus, and a
chip-level test runs the three on three engines. Claude wrote the two programs
and their tests at my request; see docs/ai-use.md.

*Note, 2026-12-27, answers.* Two more rows are new: 51, a DALI controller that
reads a control gear's answer, which row 34 could not; and 52, a receiver for
the RC-5 frames that row 42 sends. Claude wrote the two programs and their
tests at my request; see docs/ai-use.md.

*Note, 2026-12-27, biphase mark code.* Two more rows are new, and both fit in
part: 53, the packets of USB Power Delivery, and 54, those of a Qi power
receiver. One sender and one receiver serve both. Claude wrote the two programs
and their tests at my request; see docs/ai-use.md.

*Note, 2026-12-28, 10 Mbit Ethernet.* Row 13 said that the frames of 10 Mbit
Ethernet do not fit, because of the clock and because of the host port. That was
wrong. In simulation, with a clock of 60 MHz, `programs/eth_tx.s` sends whole
frames of up to 108 bytes: two engines take turns on one pin, and the queue that
feeds them is full before a frame begins. `programs/eth_rx.s` receives frames of
up to 150 bytes, and one chip with both programs takes turns. The chip is
constrained and signed off at 50 MHz, and nothing has run at 60 yet at gate
level or on a board. Row 13 and its note, the second table, gaps A and K and the
end of note 20 now say what fits and what does not. Claude found this and wrote
the programs and their tests at my request; see docs/ai-use.md.

*Note, 2026-12-28, naming a line.* No row is new. Row 47 measures a line, and
mockingbird/identify.py now takes those bytes from a line that nobody has
named and says what is on it: a UART with its rate and format, CAN, an
infrared remote control, 23 names in all, or that it cannot tell.
docs/naming-a-signal.md has how it decides, where it ends, what it was tried
on and what it got wrong. Claude wrote the tool and its tests at my request;
see docs/ai-use.md.

*Note, 2026-12-28, inhibit.* Both receivers of row 9 lost their place when a PC
held CLK low between two bytes, as a PC can after each one. Claude found that
with a recording of a real keyboard on a PC, from the sigrok project. Each
program now has one instruction more, and two such recordings are among the
tests. The one that checks the parity bit also waits for an idle line when it
finds itself out of step; see docs/ai-use.md.

*Note, 2027-01-01, known parts.* Three more rows are new, and none of them
needed a new program: 57, five parts on the I2C controller of row 5; 58, a radio
and an Ethernet controller on the SPI controller of row 3; and 59, an RFID tag's
code from the Manchester transmitter of row 20. Claude wrote the tests and the
simulated parts at my request; see docs/ai-use.md.

Rows come from the competition page: the three required protocols at the
settings it suggests (common UART baud rates, SPI modes 0 to 3, I2C at 100
and 400 kHz), its stretch goals (low-speed USB, 10 Mbit Ethernet) and the
others it names (JTAG, SWD, PS/2, CAN). Four more rows were already planned:
WS2812, 1-Wire, SPI target and I2C read. The planned Manchester row became
the 10 Mbit Ethernet row.

Each row is judged against the whole chip, not only the instruction set.
"Program and paced test" means a program in `programs/` and a test in
`tests/test_probe.py` that runs it in the Python model with the host limited
to the real port's rate. "Paper" means an assessment with reasons, not run.

## What the chip gives

| Resource | Version 0 |
|---|---|
| Clock | 50 MHz, the rate the design was hardened at. The page says the demo board can supply 60 MHz; that has not been hardened. |
| Engines | 1. Nothing runs concurrently. |
| Program | 32 words, 9 instructions, no subroutines |
| Data path | 8-bit X, Y, ISR, OSR |
| Timing | one instruction per tick, tick = CLKDIV clocks, 0 to 15 extra ticks per instruction |
| Inputs | seen 2 clocks late (synchronizer) |
| FIFOs | 4 bytes each way |
| Host port | one byte per 24-bit frame, one direction per frame. A frame is 196 clocks at the fastest timing the spec allows (4 CS setup + 23 x 8 SCK + 4 CS hold + 4 CS high). |
| Host byte rate | 255 kB/s one way at 50 MHz, 128 kB/s each way when both directions are busy. 306 and 153 kB/s at 60 MHz. |

`model.Host` enforces the host numbers in the tests: a byte moves only every
196 clocks, accepted or refused at the same point in the frame as in
`src/host_port.v`.

## Results

The programs that receive in rows 1, 2, 6, 11, 12, 16, 19, 24, 27, 33, 35, 37,
47 and 50 to 54 were also given recordings of real devices, row 50 those of a
generator, and read in them what sigrok's decoders read:
`tests/test_recorded_devices.py`. Source, license and limits are in
`tests/recordings/README.md`.

| # | Protocol and setting | Verdict | Evidence | v1 |
|---|---|---|---|---|
| 1 | UART, 9600 to 230400 baud | Fits | program and paced test | - |
| 2 | UART, 460800 and 921600 baud | Fits, in simulation: two programs at 9 ticks per bit, CLKDIV 6 and 12, both +0.47 %. With the frames back to back the receiver follows a sender from 4.25 % slow to 3.93 % fast of the nominal rate (note 2). No real UART has been on the wires | programs written by hand from `docs/uart-fast-brief.md`; paced tests in `tests/test_uart_fast.py`: senders at 97, 100 and 103 % of both rates at every quarter-clock alignment, 400 bytes back to back, a bad stop bit, a full RX FIFO, both programs on two engines of one chip, and the receiver's window pinned from both sides; five chip-level tests: 64 bytes each way at once with cocotbext-uart on both lines, its source 2.95 % fast and slow, the transmitter clock for clock with the model, sigrok's uart decoder on both lines; 20 versions with one change each, 19 caught and one that still meets the brief | proved |
| 3 | SPI controller, modes 0 to 3 | Fits | four programs, paced loopback test per mode | - |
| 4 | I2C controller write, 100 and 400 kHz | Fits. In standard mode the shipped CLKDIV 50 (83.3 kHz) holds every time at every rise time the specification allows; CLKDIV 42 (99.2 kHz) only up to a 680 ns rise (note 4) | bus-timing tests: every specification limit with 50 ns to spare, with ideal edges and, in `tests/test_i2c_rise.py`, on a model of an RC rise with the chip's input switching at 0.3, 0.5 and 0.7 VDD; paced tests against a target that answers late in `tests/test_i2c_late_target.py`; writes to Microchip's 24LC256 model on the RTL | - |
| 5 | I2C read with repeated START | Fits, as a host-driven pump. In standard mode the shipped CLKDIV 40 (89.3 kHz) holds every time at every rise time the specification allows; CLKDIV 36 (99.2 kHz) only up to a 680 ns rise (note 5) | program written by hand; paced tests in `tests/test_i2c_read.py` and, against a target that answers late, in `tests/test_i2c_late_target.py`; the bus times on a model of an RC rise with the chip's input switching at 0.3, 0.5 and 0.7 VDD in `tests/test_i2c_rise.py`; two chip-level tests; reads from Microchip's 24LC256 model on the RTL | proved |
| 6 | SPI target | Fits, with CS used only to find the first frame | program written by hand; paced tests in `tests/test_spi_target.py`; chip-level test | proved |
| 7 | JTAG | Fits, as a host-driven bit pump | program and tests by Claude: model tests in `tests/test_jtag.py` against Claude's own TAP, which checks set-up, hold and both TCK times, with the header's claims measured at CLKDIV 1, 2 and 4 and the latest TDO that is still read pinned from both sides at CLKDIV 1 to 8; a chip-level test clock for clock with the model, read back by sigrok's jtag decoder; Hazard3's debug transport module in Verilog on the RTL, with its TDO at once and late; 25 broken versions, 24 caught and one that only starts a tick later | proved |
| 8 | SWD host (version 1 chip) | Fits in the 64 words, both pages, with the engine running the packet | program written by hand from `docs/swd-brief.md`; paced tests in `tests/test_swd.py` against Claude's simulated debug port, the brief's eight times held with the port answering 0 to 400 ns late; two chip-level tests clock for clock with the model, one beside UART on a second engine; sigrok's swd decoder on the RTL's run; OpenDAP's debug port in Verilog on the RTL, answering at once and 400 ns late; 34 versions with one change each, 25 caught and 9 that still meet the brief | proved |
| 9 | PS/2, device to host | Fits: `programs/ps2_rx.s` without the parity check, `programs/ps2_rx_parity.s` with the parity bit and the stop bit checked in the engine, `programs/ps2_rx_timeout.s` with the same checks and a time limit on the clock edges of a frame. All three pass over the pulse with which a PC inhibits the device between two bytes; the second finds its place again at an idle line after a lost clock edge, and the third loses the frame with the lost edge and no other (note 9) | programs and tests by Claude: model tests in `tests/test_ps2.py` with Claude's own device at every corner of the protocol's clock and data times, the largest CLKDIV and the fastest clock pinned from both sides, and each shortfall stated by a test; a chip-level test of four frames that pops the model's bytes; sigrok's ps2 decoder on the wires of three of them; 66 versions with one change each, 58 caught and 8 not: 7 with a spare tick where there is time for it, and one without the last JMP, which the chip-level test of the recording catches. The checking receiver: model tests in `tests/test_ps2_parity.py` with all 256 bytes sent good, with the wrong parity bit and with a stop bit of 0, every corner of the table with good and wrong frames mixed, its largest CLKDIV pinned from both sides, and the wait after a stop bit of 0 at its length and at both ends of its range of CLKDIVs; a chip-level test beside row 18's transmitter in which sigrok's ps2 decoder prints "Parity error" for the frame the chip drops; 149 versions with one change each, 136 caught and 13 with a spare tick where there is time for it. Both, in `tests/test_ps2_inhibit.py`: two recordings of real keyboards from the sigrok project, one with a PC that inhibits it after every byte, all 18 bytes of each read; inhibit pulses of every length and place, at every alignment and at the largest CLKDIV; and on the RTL the first key of the recording with a PC, read by sigrok's ps2 decoder too, and a lost clock edge with an idle line after it. The receiver that times the clock: model tests in `tests/test_ps2_timeout.py` with all 256 bytes sent good and with each fault, every corner of the table, the limits for CLK high and CLK low and the range of CLKDIVs pinned from both sides, a lost edge at each of the eleven places, a frame that the host cuts short, and the two recordings with each of their clock edges taken out in turn, where it loses that frame alone every time; three chip-level tests, with sigrok's ps2 decoder on the wires of the recorded key; 155 versions with one change each, 147 caught and 8 not: three with a spare tick where there is time for it, two with a jump into the wait one instruction late, where the first look begins it again, two with two instructions in an order that makes no difference, and one with a tick more between two waits, where the second takes an edge that came in it | proved |
| 10 | PS/2, host to device (version 1 chip) | Fits in 32 words, one page: the parity bit is made in the engine and the device's acknowledge goes back to the host as a byte (note 10) | program and tests by Claude: model tests in `tests/test_ps2_tx.py` against Claude's own device, which reports a request shorter than 100 us and a DAT that moves while CLK is high: all 256 bytes, every corner of the clock, a device that does not acknowledge, no device, a host that pops nothing, the CLKDIV range 44 to 361 pinned from both sides, and row 9's checking receiver on the same wires; a chip-level test of two bytes, every pad as in the model on every clock, the first byte read by sigrok's ps2 decoder; 141 versions with one change each, 113 caught and 28 not: 23 with a spare tick where the device sets the pace, five of which put a bit later than the header says and are not measured (four over CLKDIV 300 only, and one the stop bit after a parity bit of 0, by a tick at every CLKDIV), four with two instructions in an order that makes no difference, and a count of the zeros in place of the ones, which has the same parity in eight bits | proved |
| 11 | CAN (version 1 chip) | Fits in part. A transmitter in 64 words, both pages, that waits for a free bus, sends the start bit, stuffs, loses an arbitration within the bit and reads the ACK slot, and a listener in 26 words. The CRC is the host's, and nothing on the chip acknowledges a frame or sends an error frame, so it is not a full node (note 11) | programs and tests by Claude: model tests in `tests/test_can.py` on a bus with Claude's own nodes, which check stuffing, form and CRC and acknowledge only a right frame: the transmitter's pad equal to the stuffed frame on every clock, at four bit rates; arbitration against a node at 18 starts and between two engines; the listener with frames three bits apart and its window of senders pinned from both sides; each shortfall stated by a test; a chip-level test with two transmitters, the listener and a node on one bus, every pad as in the model on every clock, with sigrok's can decoder reading the three frames; 387 versions of the two programs with one change each, 343 caught and 44 that still meet the header: a spare tick where no bit is on the bus, two instructions in an order that makes no difference, a guard that changes nothing, a PUSH or PULL that blocks or does not, and a sample point one tick off that reads the same window | proved, for the transmitter and the listener |
| 12 | Low-speed USB (version 1 chip) | Fits in part. A transmitter of packets in 64 words, both pages, that does the NRZI coding, the bit stuffing and the end of packet and moves both lines in one clock, and a listener in 32 words that syncs on every edge of D+ and marks the end of each packet. CRC5 and CRC16 are the host's, and no program can answer a packet in time, so it is neither a device nor a host (note 12) | programs and tests by Claude: model tests in `tests/test_usb.py`: the transmitter's two pads equal to the line states of the packet on every clock; the CRC functions held to known packets; the listener with packets two bit times apart from a sender at 1.5 Mbit/s and its window of senders pinned from both sides, with every edge on time and with edges 75 and 152 ns early or late; each shortfall stated by a test; sigrok's usb_signalling and usb_packet decoders, which compute both CRCs themselves, reading a SETUP stage from the model's lines; a chip-level test with a status stage on two pads and an answer from another sender, every pad as in the model on every clock, with the same decoders; 393 versions of the two programs with one change each, 363 caught and 30 that still meet the header: a spare tick where no bit is on the lines, two instructions in an order that makes no difference, a guard that changes nothing, a first count that the SYNC sets again, and a first sample one tick off | proved, for the transmitter and the listener |
| 13 | 10 Mbit Ethernet, 10BASE-T (version 1 chip) | Fits in part, in simulation and with a clock of 60 MHz, where the chip is signed off at 50: a sender in 54 words on all four engines, for whole frames of up to 108 bytes, and a receiver in 32 words on one, for frames of up to 150 with the other three as its queue. One chip with both takes turns, for 107 bytes in and 108 out. The standard goes to 1518. The check sequence is the host's. The receiver takes edges that are 8.2 ns off, where 13.5 are asked for, and after a frame of 64 bytes it hears the next one from 168 us on, where 9.6 are allowed. At 50 MHz half a bit is 2.5 clocks. The link pulse alone fits at 50 MHz, in 8 words (note 13) | programs and tests by Claude: model tests in `tests/test_eth_tx.py`: both pins equal on every clock to the line that `mockingbird/ethernet.py` defines, for seven kinds of frame, two frames in a row and the longest frame, which is pinned from both sides; a host that is too slow; the link pulses between frames; a chip-level test with a link pulse and frames of 64 and 108 bytes through the host port at its fastest, every pad as in the model on every clock, with sigrok's ook decoder reading every bit after the first; 234 versions of the sender with one change each, 215 caught and 19 that move the start of a frame or change nothing on the line. The receiver in `tests/test_eth_rx.py`: seven kinds of frame at every twelfth of a clock; every edge moved, in five patterns, with the limit pinned from both sides; a sender that is up to 2 % fast or slow, with the edges it then leaves room for; a line that opens late, a wrong first bit, wrong preambles and delimiters, link pulses and frames that break off; the longest frames with the host at any place; what follows a frame that came in, pinned from both sides. Both programs in `tests/test_eth_port.py`: one chip that takes turns, two frames in without a turn, and one chip that hears another. Two chip-level tests: a frame of 150 bytes; and an ARP request and a ping that one chip takes in and answers; the edges that come in are moved by 8.2 ns, and sigrok's decoder reads all five frames. 157 versions of the receiver with one change each, 147 caught and 10 that do the same a clock later or look at an idle line once more or less. The link pulse at 50 MHz: a model test of three pulses and a chip-level test of the first; 36 versions, all caught | proved, for both directions and the link pulse |
| 14 | WS2812 LEDs | Fits the first WS2812B datasheet; misses limits of the WS2812B-V5 datasheet and of the original WS2812's (note 14) | program written by hand; paced tests in `tests/test_ws2812*.py`; chip-level test | - |
| 15 | 1-Wire master, standard and overdrive speed (version 1 chip) | Fits in 23 words, one page, both speeds from the same words | program written by hand from `docs/onewire-brief.md`; paced tests in `tests/test_onewire.py` against Claude's simulated devices, the brief's eleven times held at both speeds with 50 ns to spare, the device at every corner of its four data-sheet windows on a wire that rises at once and slowly; three chip-level tests, one clock for clock with the model and one beside UART on a second engine; sigrok's 1-Wire decoders on the RTL's run; sockit_owm's device model in Verilog on the RTL at both speeds; 29 versions with one change each, 17 caught and 12 that still meet the brief | proved |
| 16 | I2C target, 100 and 400 kHz (version 1 chip) | Fits in the 64 words, both pages; at any address but 0x01, which UM10204, table 4, reserves; the chip has no filter for the spikes a fast-mode device has to suppress (note 16) | program and tests by Claude: model tests with every limit and 50 ns to spare, random traffic with a second device and with CLR at random clocks, clock pulses between a STOP and the next START, controller and target on two engines of one chip; three chip-level tests; cocotbext-i2c's controller and sigrok's decoder on the RTL; 282 versions with one change each, 220 caught and 62 that still meet the header | proved |
| 17 | MDIO controller, IEEE 802.3 clause 22 (version 1 chip) | Fits in 29 words, one page | program and tests by Claude: model tests of the clause 22 times as commonly quoted, each with 50 ns to spare, with Claude's own PHY model answering up to 350 ns late; random traffic, two controllers at once; a chip-level test clock for clock with the model, read back by sigrok's mdio decoder; 20 broken versions all caught | proved |
| 18 | UART transmitter, 8E1, the parity bit worked out in the engine (version 1 chip) | Fits in 23 words, one page: every bit is 8 ticks whatever the data, and the host pushes the data byte and nothing else (note 18) | program and tests by Claude: model tests in `tests/test_uart_parity.py` that compare every clock of the line with the 8E1 frame of each byte: all 256 bytes back to back at CLKDIV 54, at CLKDIV 27 and 108, 22 bytes each alone, a slow host, a CLR in a frame, and no pin read; a chip-level test beside row 9's checking receiver, level for level with the model, read by sigrok's uart decoder set to even parity; 107 versions with one change each, 106 caught and one that only starts a tick later | proved |
| 19 | UART receiver, 8E1, the parity bit and the stop bit checked in the engine (version 1 chip) | Fits in 16 words: a frame with the wrong parity bit or a stop bit of 0 pushes nothing (note 19) | program and tests by Claude: model tests in `tests/test_uart_rx_parity.py`: all 256 bytes sent good, with the wrong parity bit and with a stop bit of 0, every ninth alignment against the tick, the window of senders pinned from both sides, a full FIFO, a CLR in a frame, and 60 bytes from row 18's transmitter on a second engine; a chip-level test of six frames in which sigrok's uart decoder, set to even parity, names the two frames the chip drops; 83 versions with one change each, 82 caught and one that adds a spare tick before the first frame | proved |
| 20 | Manchester line code, transmitter and receiver (version 1 chip) | Fits in 18 and 17 words: the engine codes and decodes the line with no XOR, 16 ticks a bit, up to 3.125 Mbit/s at CLKDIV 1 (note 20) | programs and tests by Claude: model tests in `tests/test_manchester.py` that compare every clock of the transmitter's line with the code of its bytes: all 256 bytes, CLKDIV 1, 2, 5 and 25, the pad read back late; the receiver with all 256 bytes, every alignment, and its window of senders and its shortest pause between frames pinned from both sides; both programs on two engines; a chip-level test at CLKDIV 1, every pad as in the model on every clock, with sigrok's ook decoder reading the bits of the first frame; 172 versions of the two programs with one change each, 165 caught and 7 that still meet the header: a spare tick before a frame or after a stuck line, two instructions in an order that makes no difference, and one more look for an edge | proved |
| 21 | DMX512 transmitter (version 1 chip) | Fits in 25 words, one page: the break, the mark after it, the start code and up to 512 slots with two stop bits, at 250 kbaud exactly. Transmit only (note 21) | program and tests by Claude: model tests in `tests/test_uart_tx_frames.py`: bytes and breaks held to the frame on every clock; a frame with all 512 slots from a paced host, with the times of ANSI E1.11 for a transmitter; sigrok's dmx512 decoder reading a frame of 24 slots; a chip-level test with a DMX512 frame and a LIN frame, every pad as in the model on every clock, with sigrok's dmx512 and lin decoders; 117 versions of the program with one change each, 115 caught and 2 that still meet the header: a spare tick before the first count is taken, and a configuration bit that the program does not use | proved, for a transmitter |
| 22 | Modbus RTU frames on RS-485 (version 1 chip) | Fits, with the same 25 words as row 21: the frame's bytes back to back as 8N2, and a pin that turns the bus driver on one bit time before the frame and off after it. The CRC is the host's, and nothing here receives the answer (note 22) | tests by Claude in the same file: a request at 115200 and 9600 baud with the driver-enable pin's times on every clock; sigrok's modbus decoder, which computes the CRC itself, reading the request's fields and "CRC correct", and not that for a wrong CRC. On the chip only as the program of row 21 | proved in the model, for a transmitter |
| 23 | LIN master frames (version 1 chip) | Fits, with the same 25 words as row 21: a break of 13 bit times, the delimiter, the sync byte, the identifier, the data and the checksum at 19200 baud. The identifier's parity bits and the checksum are the host's, and a slave's answer is not read (note 23) | tests by Claude in the same file: a frame at CLKDIV 326 with its header inside LIN's limit; sigrok's lin decoder, which computes the checksum itself, reading the frame and naming a wrong checksum; the chip-level test of row 21 sends a LIN frame at 250 kbaud | proved, for frames that the master sends whole |
| 24 | MIDI, 31250 baud | Fits with the shipped programs of row 1 and no new one: CLKDIV 200 is the rate exactly (note 24) | tests by Claude in `tests/test_midi.py`: the transmitter's bytes on the line; sigrok's midi decoder naming six messages; the receiver with running status and real-time bytes from senders 1 % slow and fast. Model only | proved in the model |
| 25 | I2S transmitter, 16-bit stereo (version 1 chip) | Fits in 32 words, one page: the bit clock, the word select one bit early and the data, top bit first, at 48.83 kHz. 44.1 kHz is not reached (note 25) | program and tests by Claude: model tests in `tests/test_i2s.py`: the three lines held on every clock to lines built from the format, at CLKDIV 1, 2 and 6; the specification's times for a transmitter; 300 pairs of samples from a paced host with the clock never waiting; the start from any pin levels; sigrok's i2s decoder reading the words; a chip-level test, every pad as in the model on every clock, with the same decoder; 151 versions of the program with one change each, 148 caught and 3 that still meet the header: two instructions in an order that makes no difference | proved, for a transmitter |
| 26 | NEC infrared remote control transmitter (version 1 chip) | Fits in 31 words, one page: the 38 kHz carrier, the leader, the bits as pulse distances, the last burst and the repeat code. The bit to send goes through a second pad (note 26) | program and tests by Claude: model tests in `tests/test_ir_nec.py`: bursts and pauses counted in ticks for four frames and held to the protocol's times within 2 %; the repeat code; a 16-bit address; a reader of the LED pin that is itself held to a frame built from the protocol's times; sigrok's ir_nec decoder reading a frame and a repeat code at CLKDIV 219; a chip-level test with a frame and a repeat code on two engines at CLKDIV 2, every pad as in the model on every clock; 154 versions of the program with one change each, 151 caught and 3 that still meet the header: a spare tick before the first byte is taken, and two instructions in an order that makes no difference | proved, for a transmitter |
| 27 | AM2302 (DHT22) humidity and temperature sensor (version 1 chip) | Fits in 19 words: the start, the sensor's answer and 40 bits told apart by how long the wire stays high. The checksum is the host's (note 27) | program and tests by Claude: model tests in `tests/test_dht22.py` with a sensor model in which every time of the data sheet is a parameter: readings at both ends of the data sheet's ranges; how far each time may go, pinned from both sides; a wire that rises slowly; no sensor; a host that does not pop; sigrok's am230x decoder reading the wire and checking the checksum; a chip-level test with a sensor 25 times as fast, every pad as in the model on every clock, with the same decoder; 88 versions of the program with one change each, 80 caught and 8 that still meet the header: spare ticks while the wire holds its level, and two instructions in an order that makes no difference | proved, with a simulated sensor |
| 28 | Pulse width meter, for an HC-SR04 ultrasonic ranger (version 1 chip) | Fits in 17 words: a trigger pulse, then the width of the pulse that answers as a 16-bit count of looks at the pin, kept in X and Y together (note 28) | program and tests by Claude: model tests in `tests/test_pulse_width.py`: 331 widths, each read to within 1 tick below and 2 above; one metre and four metres at CLKDIV 50; the longest pulse and one past it; no pulse; a host that pops late; a chip-level test with three pulses, every pad as in the model on every clock. No outside decoder was found for this; 76 versions of the program with one change each, 66 caught and 10 that still meet the header: spare ticks outside the measured time, and two instructions in an order that makes no difference | proved, with a simulated sensor |
| 29 | MAX7219 display driver, 74HC595 shift register, WS2801 and APA102 LED strings | Fit with the shipped mode 0 controller of row 3 and no new program: its CS is the load signal of the first and the latch clock of the second (note 29) | tests by Claude in `tests/test_spi_devices.py`, at CLKDIV 3: thirteen MAX7219 register writes held to the data sheet's times and named by sigrok's max7219 decoder; one 74HC595 and two in a chain; six WS2801 colours named by sigrok's rgb_led_spi decoder; an APA102 frame. Model only | proved in the model |
| 30 | PWM, 256 levels, for an LED or a motor driver (version 1 chip) | Fits in 13 words: a constant period of 267 ticks, all low at level 0, all high at 255, and a new level only at the start of a period (note 30) | program and tests by Claude: model tests in `tests/test_pwm.py`: the high and low times of all 256 levels counted in ticks; levels changed at odd times with no pulse cut or stretched; a CLR; sigrok's pwm decoder measuring duty cycle and period; a chip-level test with seven levels, every pad as in the model on every clock; 58 versions of the program with one change each, 55 caught and 3 that still meet the header: a spare tick at the start, and two instructions in an order that makes no difference | proved |
| 31 | Hobby servo pulses (version 1 chip) | Fits in 18 words: a pulse of 0.5 to 2.54 ms in 256 steps of 8 us, every 19 to 21 ms, repeated with the last position until a new one comes (note 31) | program and tests by Claude: model tests in `tests/test_servo.py`: pulses and the time between them counted in ticks for thirteen positions; positions changed in the middle of a pulse; the program's own rate, with sigrok's pwm decoder measuring the pulse and the period; a chip-level test with two positions, every pad as in the model on every clock; 81 versions of the program with one change each, 77 caught and 4 that still meet the header: spare ticks before the first pulse, and two instructions in an order that makes no difference | proved |
| 32 | Stepper motor driver, step and direction (version 1 chip) | Fits in 15 words: runs of up to 127 steps, each with its direction and its own speed, so that a row of runs is a ramp. The host counts the position (note 32) | program and tests by Claude: model tests in `tests/test_stepper.py`: every number of steps both ways; high and low times for five speeds; the direction set 4 ticks before the first step; a ramp of seven runs; the times of two common drivers; sigrok's stepper_motor decoder measuring speed and counting the position; a chip-level test with a ramp of 44 steps, every pad as in the model on every clock, with the same decoder; 70 versions of the program with one change each, 69 caught and 1 that still meets the header: a spare tick at the start | proved |
| 33 | Wiegand, a card reader's two lines, both sides (version 1 chip) | Fits: a transmitter in 25 words, any number of bits up to 256, and a receiver in 9 words that pushes a byte for every pulse. The parity bits and the end of a frame are the host's (note 33) | programs and tests by Claude: model tests in `tests/test_wiegand_tx.py` and `tests/test_wiegand_rx.py`: pulses counted in ticks for a card of 26 bits and nine other lengths; the silence between two frames; sigrok's wiegand decoder reading a card at the transmitter's own rate; the receiver with the shortest and longest pulses that readers send, its shortest pulse and gap pinned from both sides, both lines low, a line stuck low and a host that does not pop; the transmitter's lines into the receiver; a chip-level test with sixteen bits from one engine to another, every pad as in the model on every clock, with the same decoder; 113 versions of the transmitter and 41 of the receiver with one change each, 144 caught and 10 that still meet the headers: spare ticks where nothing is timed, and two instructions in an order that makes no difference | proved |
| 34 | DALI forward frames, 1200 baud Manchester (version 1 chip) | Fits in 23 words: the start bit, the address byte and the command byte, top bit first, and the idle time before the next frame. Nothing reads a control gear's answer (note 34) | program and tests by Claude: model tests in `tests/test_dali.py`: ten frames held on every clock to lines built from the definition; one frame at the program's own rate; the standard's times; a late second byte; how slow the pad may be, pinned from both sides; sigrok's dali decoder naming the address and the command of six frames; a chip-level test with two frames, every pad as in the model on every clock, with the same decoder; 111 versions of the program with one change each, 108 caught and 3 that still meet the header: a spare tick at the start, twice, and two instructions in an order that makes no difference | proved, for a transmitter |
| 35 | NEC infrared remote control receiver, behind a receiver module (version 1 chip) | Fits in 32 words: the leader, 32 bits told by when the next burst comes, the repeat code, and a frame that breaks off. Every one is four bytes for the host, which checks the inverted bytes (note 35) | program and tests by Claude: model tests in `tests/test_ir_nec_rx.py`: six frames, a key held down, a 16-bit address; the line of row 26's transmitter; remote controls 15 % fast and slow with bursts 100 us shorter to 160 us longer, and the limits pinned from both sides; how long a leader is; bursts that are no leader; a frame that breaks off after 1 to 32 bursts; a host that does not pop; sigrok's ir_nec decoder reading the line that the program reads; a chip-level test with row 26's transmitter on one engine and this program on another, every pad as in the model on every clock; 150 versions of the program with one change each, 132 caught and 18 that still meet the header: spare ticks where nothing near is timed, four other ways to the same place, and two instructions in an order that makes no difference | proved |
| 36 | Incremental encoder, quadrature decoder (version 1 chip) | Fits in 22 words: the position as a byte after every edge of A, two for a period, up and down and round the ends of the byte. The edges of B are not counted and there is no index input (note 36) | program and tests by Claude: model tests in `tests/test_quadrature.py`: every byte held to the count of A's edges on walks that turn round at every place of a period; both ends of the byte; the fastest encoder that turns round at will and the fastest that turns at most twice in six quarters, the second pinned from both sides; how soon B may follow A; a contact that bounces; a host that does not pop; sigrok's rotary encoder decoder counting the same lines; a chip-level test on a third engine beside row 35's two, every pad as in the model on every clock; 98 versions of the program with one change each, 93 caught and 5 that still meet the header: a tick more on a path that is not the longest | proved |
| 37 | DMX512 receiver (version 1 chip) | Fits in 15 words: a whole frame from its break to the next, every slot a byte for the host, and the frame's end shown in the status byte. One frame for every two bytes that the host pushes (note 37) | program and tests by Claude: model tests in `tests/test_dmx512_rx.py`: frames of 0 to 512 slots; frame after frame with a host that looks at the status; transmitters fast and slow, the limits pinned from both sides; how long a break is; how soon the host's bytes have to come; slots far apart; a slot without its stop bit; a host that does not pop; the line of row 21's transmitter; sigrok's dmx512 decoder reading the line that the program reads; a chip-level test with row 21's transmitter on one engine and this program on another, every pad as in the model on every clock; 74 versions of the program with one change each, 67 caught and 7 that still meet the header: a tick more where nothing near is timed | proved |
| 38 | Microwire controller for 93C46 serial EEPROMs (version 1 chip) | Fits in 18 words: frames of 1 to 256 bits with CS high and the start bit first. Read, write, erase, the two instructions that allow and forbid writing, and the status after a write were run; the two that write and erase the whole part were not (note 38) | program and tests by Claude: model tests in `tests/test_microwire.py` with a simulated 93C46: reads of one byte and of all 128; a write, the status and the read back; a write that is not allowed; erase; the organisation of 64 words of 16 bits; every time of the bus measured; the part's latest answer pinned from both sides at three CLKDIVs; a host that does not pop; a CLR with SK high; sigrok's microwire and 93xx EEPROM decoders naming the instructions; a chip-level test with a write and a read, every pad as in the model on every clock, and the same two decoders on the chip's lines; 85 versions of the program with one change each, 80 caught and 5 that still meet the header: three spare ticks, and twice two instructions in an order that makes no difference | proved |
| 39 | PDM microphone (version 1 chip) | Fits in 11 words: a clock of 1.0417 MHz for the microphone and its bit stream in bytes, 130 kB a second. The filter that makes samples of the bits is the host's (note 39) | program and tests by Claude: model tests in `tests/test_pdm_rx.py` with a simulated microphone: the bits of four streams; the clock's two halves; a tone of 1 kHz back out of the bytes within 2 %; how late the bit may come and how early it may go, pinned from both sides; the fastest clock that the host port follows, pinned from both sides; a host that does not pop; a chip-level test beside rows 37 and 40, every pad as in the model on every clock; 54 versions of the program with one change each, 52 caught and 2 that still meet the header: a tick more before the first bit, and two instructions in an order that makes no difference | proved |
| 40 | HX711, the 24-bit converter of load cells (version 1 chip) | Fits in 17 words: waits for a conversion, clocks its 24 bits out as three bytes, and 25, 26 or 27 pulses pick input and gain for the next. SCK is never high for more than a tick, so the part is not powered down by accident (note 40) | program and tests by Claude: model tests in `tests/test_hx711.py` with a simulated HX711: conversions at both ends of the range; the three gains, set before the start and while it runs; the pulses' lengths; how late the bit may come, pinned from both sides at two CLKDIVs; a host that does not pop; a CLR with SCK high; a chip-level test beside rows 37 and 39, every pad as in the model on every clock; 78 versions of the program with one change each, 74 caught and 4 that still meet the header: three spare ticks with SCK low, and two instructions in an order that makes no difference | proved |
| 41 | NES and SNES gamepads, 4021 and 74HC165 shift registers (version 1 chip) | Fits in 16 words: a latch pulse and a reading of 1 to 256 bits, a byte for every eight. The host sets the pace with one byte for each reading (note 41) | program and tests by Claude: model tests in `tests/test_gamepad.py` with a simulated pad: every button of an NES pad by itself and together; SNES pads; chains of 1 to 256 bits; reading after reading with the buttons changing; the times of LATCH and CLK; how slow the register may be, pinned from both sides at three CLKDIVs; a host that does not pop, in a reading and at its end; a CLR in a reading and with LATCH high; sigrok's SPI decoder under its NES gamepad decoder naming the buttons of three readings; a chip-level test with a SNES and an NES reading beside rows 42 and 43, every pad as in the model on every clock; 76 versions of the program with one change each, 69 caught and 7 that still meet the header: six spare ticks where nothing near is timed, and two instructions in an order that makes no difference | proved |
| 42 | Infrared remote controls in units: RC-5, RC-6, Sony SIRC (version 1 chip) | Fits in 20 words: a pattern of up to 256 units, each a burst of the carrier or a pause. RC-5 as the file stands; RC-6 and SIRC with CLKDIV and one number changed. The LED's driver needs a pull-down (note 42) | program and tests by Claude: model tests in `tests/test_ir_pattern_tx.py`: the LED on every clock against patterns of 1 to 256 units; the carrier and the unit at CLKDIV 234; RC-5 frames built from the protocol's definition, and frames one after the other 114.0 ms apart; RC-6 and SIRC frames with the two numbers changed; a byte that comes late; a CLR in a burst; sigrok's ir_rc5 and ir_rc6 decoders, behind a simulated receiver module, naming toggle bit, address and command; a chip-level test with an RC-5 frame at CLKDIV 2 beside rows 41 and 43, every pad as in the model on every clock, and sigrok's ir_rc5 decoder on the chip's pad; 92 versions of the program with one change each, 88 caught and 4 that still meet the header: a tick more before the first frame, and three times two instructions in an order that makes no difference to the LED | proved, for a transmitter |
| 43 | HDMI CEC (version 1 chip) | Fits in part. An initiator in 31 words that waits for a free line, sends the start bit and blocks of ten bits, and reads the acknowledge bit of each. A message that is not taken ends there and the program stops until the host clears it. Nothing on the chip answers as a follower, and the program does not listen while it sends (note 43) | program and tests by Claude: model tests in `tests/test_cec_tx.py` with a simulated bus and a follower that holds every time to the bus's limits: messages of 1 to 16 blocks to one follower and to all; a message that nobody takes and one to all that is refused, each ending where the bus says; where the acknowledge bit is read, pinned from both sides; the wait for a free line, pinned from both sides; message after message; bytes that come late; a host that does not pop; a CLR in a start bit; a pad left high by another program; sigrok's cec decoder naming three messages; a chip-level test with a message that is acknowledged and one that is not, beside rows 41 and 42, every pad as in the model on every clock, and sigrok's decoder on the chip's line; 147 versions of the program with one change each, 141 caught and 6 that still meet the header: three spare ticks, two changes to the instruction that only fills the start bit's time, and two instructions in an order that makes no difference | proved, for an initiator |
| 44 | Centronics printer port (version 1 chip) | Fits in 9 words: eight data lines that change in one clock, STROBE, and BUSY to hold the next byte back. It takes all eight bidirectional pads. ACK and the printer's other lines are not read (note 44) | program and tests by Claude: model tests in `tests/test_centronics.py` with a simulated printer that measures every strobe: random bytes with random busy times, more than the FIFO holds; every line by itself; the times before, in and after a strobe; how late BUSY may rise, pinned from both sides; a printer that is busy for 10 ms; four other CLKDIVs down to 1; a byte that comes late; a CLR in a strobe; sigrok's parallel decoder reading the bytes at STROBE's fall; a chip-level test with 15 bytes to a printer that is busy after three of them, every pad as in the model on every clock, and sigrok's decoder on the chip's lines; 50 versions of the program with one change each, 49 caught and 1 that is the same program: the name BUSY on another pin, and no instruction uses the name | proved |
| 45 | SPI flash memory and AVR in-system programming | Fit with the shipped mode 0 controller of row 3 and no new program: a flash instruction is one of its frames, and an AVR's RESET is its CS, so a programming session is a frame of up to 64 instructions (note 45) | tests by Claude in `tests/test_spi_parts.py` with both parts simulated. The flash, as a W25Q80DV answers, at CLKDIV 3: identification; a page written, the status asked until it is done, and read back; a program without write enable; a sector erase; the longest read of a frame, 252 bytes; how late the part may answer, pinned from both sides at two CLKDIVs. The AVR, as an ATmega168 answers, at CLKDIV 40: the signature; a page loaded, written and read back; an instruction without programming enable; the 20 ms after RESET, which the host makes; the halves of SCK against the part's rule. sigrok's spiflash and avr_isp decoders name the instructions of both. Model only | proved in the model |
| 46 | I2S microphone, 24 bits (version 1 chip) | Fits in 28 words: the chip makes the bit clock and the word select and reads the left word, three bytes a sample. A host that falls behind stops the clock (note 46) | program and tests by Claude: model tests in `tests/test_i2s_rx.py` with a simulated microphone: both ends of the range and random samples; the two clocks, tick by tick; the first left word after a program that left WS low or high; how late the microphone's bit may come, pinned from both sides at three CLKDIVs; a second microphone in the right word; the fastest clock the host port follows, pinned from both sides; a host that does not pop; a CLR in a word; sigrok's i2s decoder naming the words; a chip-level test with five samples at CLKDIV 2 beside row 47, every pad as in the model on every clock, and sigrok's decoder on the chip's pads; 139 versions of the program with one change each, 138 caught and 1 that is the same program: two instructions in an order that makes no difference | proved, for a reader of the left word |
| 47 | Input capture: SENT sensors, radio control pulses, tachometers (version 1 chip) | Fits in 15 words: a byte for every low and every high phase of a line, its length in looks 2 ticks apart. Finding a SENT message in the bytes and its checksum are the host's (note 47) | program and tests by Claude: model tests in `tests/test_capture.py`: phases of 5 to 513 ticks at 13 places of a look, each timed to 2 ticks, and a period to 2 ticks; phases too long to count, and the phase after one; the shortest phase, pinned from both sides; SENT messages at the standard's tick and 20 % under and over it, with a pause pulse, with a wrong nibble, and the slowest tick pinned from both sides; pulses of a radio control receiver; a square wave of 25 kHz; the fastest line the host port follows, pinned from both sides; a host that does not pop; a CLR in a phase; sigrok's pwm decoder measuring 20 periods and duty cycles of the same line; a chip-level test with a SENT message at CLKDIV 4 beside row 46, every pad as in the model on every clock; 71 versions of the program with one change each, all caught: 66 by these tests, and by `tests/test_identify.py`, which holds every byte and the clock of its PUSH to `mockingbird/lines.py`, the five that still meet the header, four with a tick more or less after one of the waits for an edge, inside the 2 ticks the header gives, and two instructions in an order that makes no difference | proved, for the times; SENT in part |
| 48 | HD44780 character display, 4-bit interface (version 1 chip) | Fits in 11 words: RS, E and four data lines, a byte from the host for every write of four bits, with the display's waits made by the program. Write only: the busy flag is not read (note 48) | program and tests by Claude: model tests in `tests/test_hd44780.py` with a simulated display that checks the bus times and the waits of its data sheet at every write: the start and two lines of text; random text at random places of a 20 x 4 display with clears and homes; all 256 character codes and a character of the host's own; the times on the pins; the long waits; a clear and a start without their waits, which the display refuses; the lowest CLKDIV for three oscillator speeds and for the width of E, each pinned from both sides; more bytes than the FIFO holds; a CLR in a write and a start after pins left anywhere, each followed by the start that brings the display back in step; a chip-level test with a start and two characters at CLKDIV 2, every pad as in the model on every clock; 54 versions of the program with one change each, 51 caught and 3 that still meet the header: a tick more before the first byte, two instructions in an order that makes no difference, and the name RS on another pin, which no instruction uses | proved against a simulated display |
| 49 | LIN slave that publishes (version 1 chip) | Fits in 30 words: it finds the break, reads the sync byte and the identifier, and sends the response the host pushed for that identifier, data and checksum. The sync byte is not measured, and the checksum is the host's (note 49) | program and tests by Claude: model tests in `tests/test_lin_slave.py` on a simulated bus with a master and other slaves: every one of the 64 identifiers answered by its slave only; responses of 1 to 8 data bytes with both kinds of checksum; three responses in the FIFO; another slave's bytes of zeros; how long a break has to be and how fast and slow the master may be, each pinned from both sides; long breaks, delimiters and spaces in the header; a header with nothing to send; a byte that comes late; a CLR in a response; a start while the bus is low; sigrok's uart and lin decoders naming the frame and checking its checksum; a chip-level test with the master of row 23 and row 50's listener on three engines, every pad as in the model on every clock, and sigrok's decoders on the chip's bus; 147 versions of the program with one change each, 131 caught and 16 that still meet the header: six spare ticks where nothing near is timed, nine changes to how the sync byte, whose value the program does not use, is passed over, and a jump that lands in the same place | proved |
| 50 | LIN listener (version 1 chip) | Fits in 28 words: it finds the break, reads the identifier, and pushes the bytes of the response of the one frame the host asked for, whoever sends them. The host gives the length and checks the checksum (note 50) | program and tests by Claude: model tests in `tests/test_lin_listen.py` on the same simulated bus: only its identifier's frames; responses of 1 to 8 data bytes; eight requests in the FIFO; response spaces and spaces between bytes; how fast and slow a sender may be and how long a break has to be, each pinned from both sides; a host that does not pop; a response that never comes, and the CLR that recovers; requests that come late; a start while the bus is low; the chip-level test of row 49, in which it reads the slave's response; 136 versions of the program with one change each, 119 caught and 17 that still meet the header: five spare ticks, eleven changes to how the sync byte is passed over, and a jump that lands in the same place | proved |
| 51 | DALI controller with answers: forward frame, then the control gear's backward frame (version 1 chip) | Fits in 64 words, both pages: row 34's forward frame, then a look for an answer's start bit for 13.4 ms, and the answer's eight bits read from their edges. The host pops the answer and a mark for each frame: an answer, none, or a broken one (note 51) | program and tests by Claude: model tests in `tests/test_dali_query.py` on a simulated bus with a control gear that reads the forward frames itself: seven forward frames on every clock against the definition; all 256 answer bytes; answers that begin at every clock of the standard's window and outside it, with the end of the window pinned; control gear from 75 to 125 % of the nominal speed, pinned from both sides, and answers whose half bits all differ, from 81 to 119 %; the times to the next frame against the standard, also after two control gears that answer up to 120 ticks apart; answers that stop after 0 to 7 bits; the bus held low inside an answer; two control gears at once; a bus that stays low; a host that does not pop; a late second byte; a CLR in an answer; how late the bus may follow TX, pinned from both sides; one query at the program's own rate; sigrok's dali decoder naming two queries and their replies; a chip-level test with an answered and an unanswered query beside row 52, every pad as in the model on every clock; 253 versions of the program with one change each, 246 caught and 7 that still meet the header: three waits for an edge that end 2 ticks sooner or later, two spare ticks, and twice two instructions in an order that makes no difference | proved |
| 52 | RC-5 infrared remote control receiver, behind a receiver module (version 1 chip) | Fits in 20 words: the 14 bits of a frame read from the edge in the middle of each, two bytes for the host, the second with a mark that says the frame was whole (note 52) | program and tests by Claude: model tests in `tests/test_rc5_rx.py`: 256 frames with every command of the extended protocol; a frame at the program's own rate; remote controls with half bits of 81 to 137 % and bursts 333 us shorter to 333 us longer, pinned from both sides, and both at once; when a frame is over; a burst of noise; a burst too long inside a frame; frames cut short after 1 to 13 bits; a line that stays low; a start in the middle of a frame; a host that does not pop; a CLR in a frame; the frames of row 42's transmitter through a simulated receiver module; sigrok's ir_rc5 decoder reading the line that the program reads; a chip-level test with two frames beside row 51, every pad as in the model on every clock; 98 versions of the program with one change each, 93 caught and 5 that still meet the header: two spare ticks, twice two instructions in an order that makes no difference, and a count that never runs out either way | proved |
| 53 | USB Power Delivery packets on the CC line, 300 kbit/s biphase mark code (version 1 chip) | Fits in part. A sender of 29 words and a receiver of 29: the line code both ways, the start and the end of a packet, and frames of any length. The host makes and finds preamble, symbols and CRC, and it has to answer every message in time (note 53) | programs and tests by Claude: model tests in `tests/test_bmc_tx.py`: three packets, and frames of 1 to 40 and of 2048 bits, on every clock against the definition; the times around a packet; packets one after the other; a late byte; a CLR in a packet; how late the pad may read back, pinned from both sides; sigrok's usb_power_delivery decoder naming three packets with their CRC, and warning when one symbol is wrong; and in `tests/test_bmc_rx.py`: frames of 1 to 40 bits from a line that idles low and high; senders of 240 to 340 kbit/s and edges moved by up to 500 ns, pinned from both sides; the gap between packets; every single wrong bit after the preamble; a host that does not pop; a start inside a packet; what the sender sends; a chip-level test with a hard reset from a sender to a receiver, every pad as in the model on every clock; 132 versions of the sender with one change each, 129 caught and 3 that still meet the header: two spare ticks before the first frame and two instructions in an order that makes no difference; 140 of the receiver, 134 caught and 6 that still meet the header: four times two instructions in an order that makes no difference, a jump to the next word, and a spare tick before a frame's first edge is waited for; one version only a recorded Qi receiver notices (row 54) | proved, for the line code |
| 54 | Qi wireless power, a power receiver's packets to its transmitter, 2 kbit/s (version 1 chip) | Fits in part, with row 53's two programs at another CLKDIV. The host makes and checks start bits, parity and checksum; the way from the transmitter to the receiver is another code and is not here (note 54) | programs and tests by Claude: model tests in the two files of row 53: a packet sent at CLKDIV 1042; packets read at CLKDIV 1650 from senders 4 % slow and fast, from either level of the line; the recordings of two Qi receivers, 42 packets, read as sigrok's qi decoder reads them; three packets with every single wrong bit, and the longest packets, whose preamble could be taken for a header, with every preamble; sigrok's qi decoder naming two packets that the sender sent and their checksums; a chip-level test with a signal strength packet from a sender to a receiver, beside row 53's | proved, for the line code |
| 55 | I2C line check, for the bench (version 1 chip) | Fits in 135 words: the rise of SCL and of SDA counted in clocks, four looks at both wires that tell one fault from another, and a call of every address, once more with the two wires exchanged (note 55) | program and tests by Claude: model tests in `tests/test_i2c_line_check.py` on two wires that rise as UM10204's formula says: the count at RC 0 to 3 us and three input levels, and its last value from both sides; nobody pulls up, held low, a pull-up without power, stuck high, two wires that touch, each on either wire with its own bytes and the clocks of the test pulse; all 112 addresses against `mockingbird/i2c.py`'s decoder with five targets, in both orders of the wires; every time of the standard mode at rise times of 0, 300 and 1000 ns with 50 ns to spare; a target that holds the clock; a host that comes late; a CLR in a call; a chip-level test with a target on a right bus and on one with the wires exchanged, which sigrok's i2c decoder reads, and six faults; 599 versions of the program with one change each, 458 caught and 141 that pass, each with its reason in `verification/wrong-programs/passes/` | proved, on wires made by a formula |
| 56 | DS18B20 check, for the bench (version 1 chip) | Fits in 72 words: the ROM code with its CRC, the length of the sensor's pulses, and the time of a conversion to 75 us. It can say that a sensor is not genuine and never that it is (note 56) | program and tests by Claude: model tests in `tests/test_ds18b20_check.py` with a strict sensor that notes every low outside the data sheet: its times at 16 corners; its pulses over their whole ranges; each time on the wire measured; the lowest and the highest CLKDIV; the end of a conversion on either side of a poll; the conversion times that a study gives for genuine parts and copies, and one without an end; no sensor, a short, two sensors, every wrong bit of a code; the codes and pulses of two sensors in a recording of sigrok's; a chip-level test with a whole session, which sigrok's 1-Wire decoders read, 289 polls, no sensor and a short; 321 versions of the program with one change each, 277 caught and 44 that pass, each with its reason in `verification/wrong-programs/passes/` | proved, with simulated sensors |
| 57 | I2C parts: LM75 thermometer, DS1307 clock, TCA6408A port expander, MLX90614 infrared thermometer (SMBus), a monitor's EDID | Fit with the shipped controller of row 5 and no new program (note 57) | tests by Claude in `tests/test_i2c_parts.py` with the five parts simulated: the seven temperatures of the LM75's data sheet, its limits and configuration; the clock set, started and read across the end of a year, its 56 bytes of RAM, a second that passes during a read; outputs, inputs and polarity of the expander; two temperatures with SMBus's error code, the reading that its data sheet draws, byte for byte, the code held to that one and four more of the maker's, every single wrong bit; 128 bytes of EDID in VESA's layout in one read; an address where nobody is; SCL against the 100 kHz limits. sigrok's lm75, ds1307, tca6408a and edid decoders name what is on the bus. Model only | proved in the model |
| 58 | nRF24L01+ 2.4 GHz radio and ENC28J60 Ethernet controller | Fit with the shipped mode 0 controller of row 3 and no new program: an instruction of either is one of its frames (note 58) | tests by Claude in `tests/test_net_parts.py` with both parts simulated, at CLKDIV 3. The radio: the registers after power-up, payloads of 1, 7 and 32 bytes from one radio to another with the flags of both, nobody listening, and the second try that wants CE low and high. The controller: its revision and a register of its PHY, frames of 42, 300 and 1514 bytes sent with the status that the part writes, a frame for another address left alone, two frames received and the buffer given back, by the steps that the maker's errata ask for; CS after the last clock at CLKDIV 2 and 3. sigrok's nrf24l01 and enc28j60 decoders name the instructions and give no warning. Model only | proved in the model |
| 59 | EM4100 RFID tag, the tag's side | Fits with the shipped Manchester transmitter of row 20 and no new program: the tag's 64 bits, up to 32 times in a frame without a gap (note 59) | tests by Claude in `tests/test_em4100.py`: the 64 bits by hand; three numbers, three times each on the line; the longest frame; one tag at its own rate, every half bit 256 us; two frames and the pause between them; every single wrong bit refused; the same tag with its half bits exchanged; sigrok's em4100 decoder reading the number both ways. Model only | proved in the model |

The v1 column was added on 11-29-2026. "prove" means the row is expected to work on the chip as is, and will be shown with a program and paced test. "proved" means that has been done. "leave" means the row 
stays as recorded here. A dash marks a row that already fits. No row is marked for a chip change. The reasons are in `docs/decisions.md`. Rows 7 and 9 went from "leave" to "proved" on 12-22-2026: each now has paced tests of its program in the model and a test on the RTL, described in its note. Row 10 went from "leave" to "proved" on 12-27-2026, and the link pulse of row 13 with it; so did rows 11 and 12, each for a transmitter and a listener. Rows 21 to 54 were added the same day. The frames of row 13 followed on 12-28-2026, one direction at a time.

What each row needs from the chip:

| # | Bytes per second, TX / RX | Empty TX FIFO | Full RX FIFO | Integer divider at 50 MHz | At 60 MHz |
|---|---|---|---|---|---|
| 1 | up to 23 k / 23 k | any length: the line idles | not tolerated: the sender does not wait. 4 bytes of slack, then drop with RX_OVF | yes, within 0.47 % | yes, within 1.36 % |
| 2 | 46 k and 92 k each way | as row 1 | not tolerated: the sender does not wait. 16 bytes of slack on the version 1 chip, then drop with RX_OVF | no at the shipped 8 ticks per bit (-3.1 %); yes at 9 ticks (+0.47 %) | yes at 8 ticks, but +1.73 % |
| 3 | host-limited: 128 k each way | any length: the controller owns the clock | any length: a blocking PUSH pauses the clock | no fixed rate. SCK up to clock / 6 = 8.33 MHz at CLKDIV 1, where in modes 0 and 2 MOSI is set up 20 ns before the sampling edge, CS rises 80 ns after the last SCK edge and the device's bit has to be on MISO in less than 60 ns (40, 100 and 40 ns in modes 1 and 3); CLKDIV 3 in modes 0 and 2 (2.78 MHz) and CLKDIV 2 in modes 1 and 3 (4.17 MHz) give each of these 50 ns or more (note 3) | 10 MHz; 153 k each way |
| 4 | 11 k at 100 kHz (CLKDIV 42; 9.0 k at the shipped CLKDIV 50), 37.5 k at 400 kHz, TX only | any length: SCL is held low | not used | CLKDIV 50, as shipped, gives 83.3 kHz and holds every standard-mode time at every rise time and switching level; CLKDIV 42 gives 99.2 kHz and holds them only up to a 680 ns rise; CLKDIV 12 gives 347.2 kHz and holds fast mode at every rise time (note 4) | CLKDIV 51 gives 98.0 kHz, CLKDIV 14 gives 357.1 kHz. On the RC rise, run once and held by no test: 51 up to 720 ns, 55 (90.9 kHz) and 14 at every rise time |
| 5 | 8.2 k in standard mode at the shipped CLKDIV 40 (9.1 k at CLKDIV 36), 28 k at 400 kHz, either way, measured over a five-byte read | any length: SCL is held low, or the bus is idle | any length: a blocking PUSH waits with SCL low | CLKDIV 40, as shipped, gives 89.3 kHz and holds every standard-mode time at every rise time and switching level; CLKDIV 36 gives 99.2 kHz and holds them only up to a 680 ns rise; CLKDIV 10 gives 357.1 kHz and holds fast mode at every rise time (note 5) | CLKDIV 44 gives 97.4 kHz, CLKDIV 12 gives 357.1 kHz; 8.9 k and 31 k bytes per second. On the RC rise, run once and held by no test: 44 up to 760 ns, 47 (91.2 kHz, 8.4 k bytes per second) and 12 at every rise time |
| 6 | SCK / 8 each way: 125 k at 1 MHz sustained; 446 k in a burst of 4 bytes | the controller does not wait: the slot carries the filler byte, 0x00 | the controller does not wait: the byte is dropped with RX_OVF set | no divider: it follows SCK, down to a half period of 7 clocks. 3.57 MHz in bursts of 4 bytes; 1 MHz sustained (host rate). At 3.57 MHz CS has to lead the first rising SCK edge by a full SCK period: the first MISO bit is on the pin 120 ns after CS falls, which leaves it 160 ns of set-up, and 20 ns if CS leads by half a period (note 6) | 4.29 MHz in bursts of 4 bytes, with exactly 50 ns on MISO; 1.2 MHz sustained |
| 7 | host-limited: 64 k each way (510 kbit/s) | any length: TCK stops | any length | no fixed rate. TCK up to 10 MHz at CLKDIV 1, where TDO has to be on the pin within 40 ns of TCK falling; 5 MHz at CLKDIV 2 allows 120 ns (note 7) | 12 MHz; 612 kbit/s |
| 8 | as row 7 | any length | any length | no fixed rate | same |
| 9 | 0 / up to 1.5 k | not used | 16 bytes of slack on the version 1 chip (4 on version 0), then drop with RX_OVF. The program does not hold the device off | not needed: the device clocks | same |
| 10 | up to 1.1 k / a result byte for each, at the fastest clock with the device starting 100 us after the request | any length before a frame: both wires are free | any length: a blocking PUSH waits with both wires free | not needed: the device clocks. CLKDIV 44 to 361, 50 as shipped | not measured |
| 11 | one frame at a time, 15 bytes pushed for 8 data bytes and one result byte back / 125 k of raw bus bits at 1 Mbit/s, popped by a paced host with frames three bits apart | before a frame: any length, the pad is recessive. Inside a frame: the frame ends there and the bus is let go, which the other nodes see as an error | drops bytes with RX_OVF | exact: 25 ticks a bit, CLKDIV 2 for 1 Mbit/s and 4, 8, 16 for 500, 250, 125 kbit/s. The listener follows a sender 2 % either way | not measured; with 25 ticks a bit, 60 MHz gives none of these four rates |
| 12 | one packet at a time, 15 bytes pushed for a data packet with 8 bytes / 188 k of D+ levels, popped by a paced host with packets two bit times apart | before a packet: any length, the pads are not driven. Inside a packet: the packet ends there with a proper end of packet, and a receiver sees a wrong CRC | drops bytes with RX_OVF | 33 clocks per bit is +1.0 %, inside the 1.5 % a low-speed sender is allowed. The listener reads senders of 32.0 to 34.5 clocks a bit, 32.625 to 34.0 with every second edge 75 ns off, 33.0 to 33.75 with 152 ns; the standard's senders are 32.8 to 33.8 | not measured: both programs count 33 ticks and would have to count 40 |
| 13 | one frame at a time, up to 109 bytes pushed / up to 150 popped, or 107 beside the sender | before a frame: any length, the driver is off. Inside a frame: half a bit gets longer and the frame is lost | not tolerated: the line does not wait. 115 bytes of slack, or 82 beside the sender, then drop with RX_OVF | no: half a bit is 2.5 clocks. With halves of 60 and 40 ns see note 13 | yes: 3 clocks per half bit |
| 14 | 103 k / 0 | a byte up to 80 ns late still meets the first WS2812B datasheet; later than that its low gap leaves the window, and 50 us latches the LEDs (a WS2812B-V5 latches after more than 280 us) | not used | yes: CLKDIV 2, 40 ns ticks, 80 ns worst-case margin against the first WS2812B datasheet. Against the WS2812B-V5 datasheet a 0 is high 20 ns too long and the low after a 1 is 180 ns too short, 60 ns at a byte boundary; against the original WS2812's the low after a 1 is 50 ns short inside a byte (note 14) | only after the delay fields are retimed: the program as written fails at 60 MHz. 33.3 ns ticks allow 100 ns, by calculation |
| 15 | 2.5 k / 1.2 k at standard speed, 17 k / 8.5 k in overdrive: a byte on the wire is two host bytes down and one back | any length between commands: the program waits in its PULL with the wire released | any length: a blocking PUSH waits with the wire released | CLKDIV 220 gives 4.4 us ticks for standard speed and CLKDIV 32 gives 0.64 us ticks for overdrive, with the same words | not measured |
| 16 | controller-limited: 11 k at 100 kHz, 44 k at 400 kHz, either way | any length: SCL is held low before each byte of a read | any length: SCL is held low after the byte, before its ACK | no divider: CLKDIV 1, the program follows SCL. The chip has no input filter: on a 400 kHz bus one 20 ns spike on SCL gave wrong bytes or a wrong ACK at 523 of 708 positions in a write of two bytes (note 16) | not measured: the delay fields count 20 ns clocks |
| 17 | 16 k reads a second, measured over 40 back to back (8 bytes in and 2 out each) | any length: MDC stops low between bytes | any length: MDC stops high until the host pops | CLKDIV 6: MDC at most 1.67 MHz, inside the 2.5 MHz limit | CLKDIV 7 or more: 1.71 MHz at 7 |
| 18 | 10.5 k / 0 at 115200 baud, 11 bits a byte | any length: the line idles | not used | as row 1: 8 ticks per bit, CLKDIV 54 for 115200 baud, +0.47 % | not measured |
| 19 | 0 / 10.5 k at 115200 baud, 11 bits a byte | not used | 16 bytes of slack, then drop with RX_OVF | as row 18: 8 ticks per bit, CLKDIV 54, +0.47 %; follows a sender 3.2 % fast to 3.7 % slow | not measured |
| 20 | 78 k each way at CLKDIV 5, 195 k at CLKDIV 2; 391 k on the line at CLKDIV 1, more than the port's 255 k | inside a frame a half bit is stretched until the byte comes; at CLKDIV 1 a frame of at most 15 bytes goes out of a FIFO filled with the engine stopped | drop with RX_OVF | any: a bit is 16 ticks, 3.125 Mbit/s divided by CLKDIV | not measured |
| 21 | 22.7 k / 0: a slot is 44 us, a frame with all 512 slots 22.7 ms, 44 frames a second | the line stays high and the frame goes on when the byte comes; DMX512 allows up to a second between slots | not used | CLKDIV 25: 250 kbaud exactly | CLKDIV 30: exact |
| 22 | 10.5 k / 0 at 115200 baud, 873 at 9600, 11 bits a byte | the line stays high with the driver on; a Modbus receiver ends the frame after 1.5 byte times of that, so the host has to keep ahead, which the port does from CLKDIV 3 up | not used | CLKDIV 54 for 115200 baud, +0.47 %; 651 for 9600, +0.01 % | 65, +0.16 %; 781, +0.03 % |
| 23 | 1.7 k / 0 at 19200 baud | the line stays high; a header may take 47.6 bit times and takes 38.6 with the bytes in the FIFO | not used | CLKDIV 326: 19172 baud, -0.15 % | 391: 19182 baud, -0.10 % |
| 24 | 3.1 k each way, 10 bits a byte | any length: the line idles | 16 bytes of slack, then drop with RX_OVF | CLKDIV 200: 31250 baud exactly | CLKDIV 240: exact |
| 25 | 195 k / 0: four bytes for a pair of samples, 48.83 k pairs a second | SCK stops high and the bits go on when the byte comes, which is a gap in the sound | not used | CLKDIV 2: a bit clock of 1.5625 MHz, 48.83 kHz, +1.7 %. 44.1 kHz is not reached: 16 ticks a bit give 48.83 or 39.06 kHz | not measured: CLKDIV 2 is 58.59 kHz |
| 26 | 6 bytes for a frame of 68 ms / 0 | the LED stays off and a pause grows: a receiver drops the frame | not used | CLKDIV 219: a carrier of 38.05 kHz, +0.1 % | CLKDIV 263: 38.02 kHz |
| 27 | 1 byte / 5 bytes for a reading of 4.5 to 6.3 ms; the sensor allows one in 2 s | the program waits for the byte with the wire released | the byte is dropped with RX_OVF set, and the program stays in step with the sensor | CLKDIV 250: a tick of 5 us exactly | CLKDIV 300: exact |
| 28 | 1 byte / 2 bytes for a measurement | the program waits for the byte with the trigger low | the program waits at its PUSH and loses nothing; the next trigger is late | CLKDIV 50: a tick of 1 us and a look every 2 us, which is 0.34 mm of distance; pulses up to 131 ms | CLKDIV 60: the same |
| 29 | host-limited, as row 3: 128 k each way | as row 3 | the clock waits: the host has to pop a byte for every byte sent, also from a device that sends none | CLKDIV 3: SCK 2.78 MHz and every time of the program 60 ns or more | not measured: CLKDIV 3 is 3.33 MHz |
| 30 | 1 byte for a new level / 0 | the level stays: PULL NOBLOCK gives the program its last level again | not used | CLKDIV 9: 20.8 kHz; CLKDIV 187: 1.00 kHz; CLKDIV 1: 187 kHz | CLKDIV 11: 20.4 kHz |
| 31 | 1 byte for a new position / 0 | the pulses go on with the last position | not used | CLKDIV 200: a tick of 4 us, 8 us for a step of the position, 50.04 Hz at the middle | CLKDIV 240: the same |
| 32 | 2 bytes for a run of up to 127 steps / 0 | STEP stays low until the next run comes: the motor stops | not used | CLKDIV 50: a tick of 1 us; 1923 to 100,000 steps a second | CLKDIV 60: the same |
| 33 | sending: 5 bytes for a card of 26 bits / 0. Receiving: 0 / a byte for every bit, 500 a second from a reader | sending: the time to the next pulse grows, which a controller takes for the end of the frame | receiving: the byte is dropped with RX_OVF set | sending: CLKDIV 1250, a tick of 25 us. Receiving: CLKDIV 100, a look at both lines every 8 us | CLKDIV 1500 and 120: the same |
| 34 | 2 bytes for a frame, 28 ms with its idle time / 0 | between frames the line idles; inside a frame a half bit stretches and the frame is lost | not used | CLKDIV 2604: 1200.08 baud, +0.006 % | CLKDIV 3125: 1200 baud exactly |
| 35 | 0 / 4 bytes for a frame of 68 ms and 4 for a repeat code | not used | the program waits at its PUSH: frames are lost, the bytes stay in groups of four | CLKDIV 1758: a tick of 35.16 us, 32 to the 1.125 ms of a 0. Remote controls from 16 % fast to 19 % slow are read | CLKDIV 2109: 35.15 us |
| 36 | 0 / a byte for every edge of A, up to 125 k a second, 167 k with few turns | not used | the byte is dropped with RX_OVF set; the count goes on, so the next byte is the position again | CLKDIV 25: a quarter of a period of 4 us or more, 62,500 periods a second; 3 us, 83,000 periods, for an encoder that turns round at most twice in six quarters | CLKDIV 30: the same |
| 37 | 2 for a frame / 22.7 k: a slot every 44 us | the program waits and frames pass unread. With breaks of 88 us, the shortest, a host that looks at the status as fast as its port goes gets every frame | the slot is dropped with RX_OVF set; the frame's end is still marked | CLKDIV 25: 250 kbaud exactly. Transmitters from 5.8 % fast to 3.8 % slow are read | CLKDIV 30: exact |
| 38 | 55.6 k each way inside a frame: a byte is 60 ticks, 18 us | the program waits at its PULL with SK low | the program waits at its PUSH with SK low; nothing is lost | CLKDIV 15: SK at 476 kHz, and the part has 540 ns for its bit. CLKDIV 10 for parts on 2.5 V and more | CLKDIV 18: the same times |
| 39 | 0 / 130 k | not used | the byte is dropped with RX_OVF set; the clock goes on | CLKDIV 6: 1.0417 MHz. CLKDIV 4, 1.5625 MHz, is the fastest whose bytes the host port can take | CLKDIV 7: 1.0714 MHz |
| 40 | 1 to change the gain / 3 for a conversion, 30 or 240 a second | the gain stays as it was | the program waits at its PUSH with SCK low, so the HX711 does not power down | CLKDIV 25: SCK high for 0.5 us. CLKDIV 10, 0.2 us, is the fastest the HX711 takes | CLKDIV 30: the same; 12 the fastest |
| 41 | 1 for a reading / 1 for every 8 bits: a reading of 8 bits takes 174 us, one of 16 takes 327 us | the program waits with LATCH low and CLK high | the program waits at its PUSH with CLK high; the register keeps its place and nothing is lost | CLKDIV 150: a tick of 3 us, LATCH high for 12 us as a console makes it. The register has 8.94 us for its bit | CLKDIV 180: the same times |
| 42 | 1 for every 8 units, 141 a second for RC-5 / 0 | between frames: any length, the pad is not driven. Inside a frame: the program waits with the LED off, so the pause there is longer | not used | CLKDIV 234: 35.61 kHz and a unit of 889.2 us for RC-5. CLKDIV 236 for RC-6, 35.31 kHz and 443.7 us; CLKDIV 211 for SIRC, 39.49 kHz and 599.2 us | CLKDIV 281, 283 and 253: 35.59, 35.34 and 39.53 kHz |
| 43 | 2 for a block / 1 for a block, 41 blocks a second | between messages: any length, the line is let go. Inside a message: the program waits with the line let go, and the follower gives the message up | the program waits at its PUSH in the acknowledge bit with the line let go, and the follower gives the message up | CLKDIV 7500: a tick of 150 us, a bit of 2.4 ms | CLKDIV 9000: the same times |
| 44 | 111 k if the printer is never busy / 0 | the program waits with STROBE high and the last byte on the lines | not used | CLKDIV 50: a tick of 1 us, 9 us a byte. Below CLKDIV 22 the host port is the limit, 255 k a second, and every byte is still right down to CLKDIV 1 | CLKDIV 60: the same times |
| 45 | host-limited, as row 3: 128 k each way | as row 3: the clock waits with CS low, and so with an AVR's RESET low | the clock waits: the host has to pop a byte for every byte sent | CLKDIV 3 for the flash: SCK 2.78 MHz. CLKDIV 40 for an AVR on its 1 MHz clock: 208 kHz, each half of SCK 2.4 us | not measured: CLKDIV 3 is 3.33 MHz, and CLKDIV 48 gives the AVR the same times |
| 46 | 0 / 3 for a sample: 48.8 k a second at CLKDIV 6 | not used | the program waits at its PUSH with SCK high: the clock stops and the bytes stay three to a sample | CLKDIV 6: SCK 1.0417 MHz, a sample at 16.28 kHz. CLKDIV 2: 3.125 MHz and 48.83 kHz, the fastest the host port follows | CLKDIV 7: 1.0714 MHz and 16.74 kHz |
| 47 | 0 / 1 for every phase of the line; the port follows a phase every 200 clocks | not used | the byte is lost and RX_OVF is set; the host no longer knows low from high and clears the engine | CLKDIV 19: a look of 0.76 us, for a SENT tick of 2.4 to 3.6 us. CLKDIV 200: a look of 8 us, for pulses of 1 to 2 ms | CLKDIV 23 and 240: looks of 0.767 and 8 us |
| 48 | 1 for a write of four bits, 2 for a character: 7.3 k characters a second / 0 | the program waits with E low and the last four bits on the lines | not used | CLKDIV 60: a tick of 1.2 us, a write every 68.4 us. CLKDIV 33 is the lowest for a display whose oscillator runs at the data sheet's 270 kHz | CLKDIV 72: the same times |
| 49 | 2 and the response's bytes for a response / 0 | the program waits at its PULL and headers pass unanswered; inside a response it waits with the bus let go, which makes a gap | not used | CLKDIV 326: 19172 baud, where LIN's fastest rate is 19200. The master may be 4.6 % faster or slower | CLKDIV 391: 19182 baud |
| 50 | 2 for a frame / the response's bytes, 1.9 k a second at most | the program waits at its PULL and frames pass unread | the byte is lost and RX_OVF is set; the program goes on | CLKDIV 326: 19172 baud. A sender may be 3.7 % faster or 4.6 % slower | CLKDIV 391: 19182 baud |
| 51 | 2 bytes for a frame, 28 ms with the time for its answer / 2 for a frame: the answer and a mark | between frames the bus idles; inside a frame a half bit stretches and the frame is lost | the answer or its mark is lost and RX_OVF is set; the program goes on | CLKDIV 2604: 1200.08 baud, +0.006 %. A control gear's half bit may be 75 to 125 % of the chip's | CLKDIV 3125: 1200 baud exactly |
| 52 | 0 / 2 for a frame, 18 a second while a key is held | not used | the byte is lost and RX_OVF is set; the program goes on | CLKDIV 5556: a half bit of 888.96 us, where RC-5 has 888.89. A remote control's half bits may be 81 to 137 % of that | CLKDIV 6667: 888.93 us |
| 53 | 2 bytes for a packet and 1 for 8 bits, 37 k a second inside a packet / 37 k a second and 1 for the end | between packets the line is let go; inside one a half bit stretches and the packet is lost | the byte is lost and RX_OVF is set; the program goes on | sender CLKDIV 7: 297.6 kbit/s, -0.8 %, where 270 to 330 are allowed. Receiver CLKDIV 10: 240 to 340 kbit/s are read | sender CLKDIV 8: 312.5 kbit/s; receiver CLKDIV 12 |
| 54 | 2 bytes for a packet and 1 for 8 bits, 250 a second / 250 a second and 1 for the end | as row 53 | as row 53 | sender CLKDIV 1042: 1999.4 bit/s, -0.03 %; receiver CLKDIV 1650 | sender CLKDIV 1250: 2000 bit/s exactly; receiver CLKDIV 1980 |
| 55 | 2 for a run, the address to begin with in each order / 4, then 1 for each address that answers and 2 zeros | the program waits after the first four bytes and after the first list, with both wires let go | the program waits with both wires let go and goes on when the host pops | CLKDIV 1: the count is in clocks of 20 ns. SCL 93 kHz on a wire that rises at once, standard mode | the count is in clocks of 16.7 ns, and the calls are too fast for the standard mode: SCL low 4.6 us, where 4.7 are asked for |
| 56 | 0 / 14 for a run, which all fit in the FIFO | not used | not reached: a run pushes 14 bytes | CLKDIV 50: ticks of 1 us. 47 to 57 work | CLKDIV 60: the same times |
| 57 | as row 5: 4 commands and 2 results for a byte on the bus | as row 5: SCL is held low until the next command | the program stops at its PUSH with SCL low until the host pops | CLKDIV 40: SCL 89.3 kHz at most, where the DS1307 and SMBus allow 100 | as row 5: CLKDIV 44, 97.4 kHz |
| 58 | host-limited, as row 3: 128 k each way | as row 3: the clock waits with CS low | the clock waits: the host has to pop a byte for every byte sent | CLKDIV 3: SCK 2.78 MHz. At CLKDIV 2 CS rises 160 ns after the last clock, where the ENC28J60 wants 210 | not measured: CLKDIV 3 is 3.33 MHz and CS rises after 200 ns, so the ENC28J60 wants CLKDIV 4 |
| 59 | 244 while the tag is sent / 0 | between frames the line idles low; inside one a half bit stretches | not used | CLKDIV 1600: 512 us a bit, the tag's own rate at 125 kHz exactly | CLKDIV 1920: 512 us exactly |

## Notes per row

**1 and 2, UART.** The shipped programs spend 8 ticks on a bit, so the baud
rate is clock / (8 x CLKDIV). At 50 MHz that lands within 0.47 % up to
230400 baud and misses 460800 and 921600 by 3.1 %, more than the roughly 2 %
a UART link tolerates on each side. Changing three delay fields in the
transmitter and two in the receiver gives 9 ticks per bit, and CLKDIV 6 then
gives 925926 baud, +0.47 %. The test sends and receives 32 bytes back to
back that way with the host paced; nothing is lost at 92 kB/s. So the rate
is a property of the program and CLKDIV together, not one host setting. At
60 MHz the 8-tick programs stay inside 2 % at every rate, but only just at
the top two. Sustained reception is bounded by the host: one pop per 196
clocks is 2.55 Mbaud at 50 MHz.

The two rates now have programs of their own on the version 1 chip, written
by hand at 9 ticks per bit: `programs/uart_tx_fast.s` (8 words) and
`programs/uart_rx_fast.s` (9 words), with CLKDIV 6 for 921600 baud and
CLKDIV 12 for 460800. Measured on 2026-12-25 in the model: every level on TX
is a whole number of bits of exactly 54 (108) clocks, and a frame is 540
(1080) clocks while a byte is waiting. With the frames back to back the
receiver takes every byte from a sender whose bit is 52.20 to 56.66 clocks
long at CLKDIV 6, and 104.40 to 113.33 at CLKDIV 12, at every quarter-clock
alignment against its ticks. Against the nominal rate that is 3.93 % fast to
4.25 % slow, where the brief asked for 3 % each way: 0.47 of a clock to
spare on the fast side and 0.73 on the slow side at 921600. With one idle
bit between the frames the fast side reaches 51.34 clocks, 5.67 % fast.
These edges are the inequalities in the receiver's header, 10 b >= 87 CLKDIV
and 9 b <= 85 CLKDIV, or 9 b >= 77 CLKDIV with an idle bit, and a test holds
them in whole clocks. On the RTL the pair ran on two engines with
cocotbext-uart on both lines: 64 bytes each way at once at 921600, 91.7 kB/s
each way with the host port's frame at 204 clocks, and 20 each way at
460800. The receiver followed the library's source 2.95 % fast and 2.95 %
slow, the nearest its whole-nanosecond bit comes to 3 %, and sigrok's uart
decoder read both lines. All of this is simulation with ideal edges: no
real UART has been on the wires, and the library's sink reads each bit once
in the middle and looks at neither the start bit nor the stop bit. The
receiver reads each bit once too and never looks at the start bit again: in
the model a low spike of 120 ns on an idle line is always taken as a start
bit and arrives as the byte 0xFF.

**3, SPI controller.** One program per mode, 16 words each. The programs
differ only in the idle level of SCK and the order of four instructions.
Each mode passes a loopback test whose decoder checks the idle level and the
sampling edge for that mode. The pins can run at 8.33 MHz, about 1 MB/s. The
host cannot: a byte out and a byte back cost two frames, 392 clocks, so a
full-duplex transfer runs at 128 kB/s and the engine waits with SCK idle in
between. The test measures that. A device with a clock timeout would object.

*At CLKDIV 1, measured 2026-12-22.* The 8.33 MHz is the rate at the shipped
divider, and it leaves a device little time. In the Python model, with ideal
edges and no device on the pins, in modes 0 and 2: MOSI is set up 20 ns
before the sampling edge and held 100 ns after it, CS falls 120 ns before the
first SCK edge and rises 80 ns after the last, SCK is high for 60 ns and low
for 60 ns, and the device's bit has to be on MISO in less than 60 ns after
the edge that shifts it out. In modes 1 and 3 the set-up is 40 ns and the
hold 80 ns, CS falls 100 ns before the first edge and rises 100 ns after the
last, and the device has less than 40 ns. All but the device's time grow in
proportion to CLKDIV; that one is 100 x CLKDIV - 40 ns in modes 0 and 2 and
80 x CLKDIV - 40 ns in modes 1 and 3. So every one of these times is 50 ns or
more from CLKDIV 3 in modes 0 and 2 (SCK at 2.78 MHz) and from CLKDIV 2 in
modes 1 and 3 (4.17 MHz). The programs keep CLKDIV 1: a real device is
checked against these times first.

**4, I2C controller write.** Every SCL cycle is 12 ticks, except the first of
each byte after an ACK, which is 15: the program fetches the next byte there.
With CLKDIV 42 the
cycle is 99.2 kHz and with CLKDIV 12 it is 347.2 kHz. The tests measure
tLOW, tHIGH, START hold, STOP setup, data setup and the SCL period on the
bus, and ask each to be at least 50 ns inside the I2C specification limit
for that mode. With ideal edges all pass at both clocks, and the smallest
margin is 80 ns. The program ships with CLKDIV 50, which is 83.3 kHz.

Two earlier versions were wrong. The first divider choice assumed 12 ticks
everywhere while the ACK clock was 11, and ran it at 108 kHz; the test
caught it. Then, until 12-01-2026, the ACK clock and the STOP had no tick to
spare. They passed with ideal edges, but an SCL rise of 600 to 860 ns took
SCL high and STOP setup down to 3.74 us against a 4.0 us minimum. The
program counts from the tick that sees SCL high, not from the rise, so a
time that starts at an SCL rise can come out a tick short. One more tick on
those two waits fixed it and made every cycle 12 ticks. A second test now
repeats the measurement at every SCL rise time up to 1000 ns at 100 kHz and
300 ns at 400 kHz, with SCL jumping from low to high that long after it is
let go, for the chip and for the measurement at the same instant. Until
12-02-2026 the tests also accepted a time exactly on its limit; they now
ask for the 50 ns of the margin rule, and the dividers were chosen for
that. In these tests only the rise of SCL is modelled. SDA and every
falling edge are ideal, but the target's SDA edges can come late:
`tests/test_i2c_late_target.py` sends a frame to a target that answers at
the longest data valid time at the four dividers, and at every time before
SCL is high at CLKDIV 4.

*A slow rise, measured where the specification measures it.* In that second
test SCL is high for the chip and for the measurement at the same instant.
The specification refers every time to the 0.3 VDD and 0.7 VDD points of
the edges (UM10204 Rev. 7.0, Table 11), so SCL high starts where a rising
SCL reaches 0.7 VDD. An input that switches below 0.7 VDD reads a slow SCL
high before that, the program starts counting, and the bus gets less SCL
high and less STOP setup than the program counted. Nobody knows where the
real pad's input switches. Since 12-23-2026 `tests/test_i2c_rise.py` lets a
released line rise as an RC curve, lets the chip's input and the target's
switch at 0.3, 0.5 and 0.7 VDD, and measures every time between the
specification's points: at every rise time in steps of 20 ns, with SDA
ideal and with SDA as slow as SCL. At 50 MHz:

| CLKDIV | SCL | Every time is 50 ns inside its limit |
|---|---|---|
| 50, as shipped | 83.3 kHz | at every rise time the mode allows, up to 1000 ns, at all three levels. The smallest are SCL high and STOP setup: 4579 ns (minimum 4000) at 1000 ns and 0.3 VDD |
| 42 | 99.2 kHz | only up to a rise time of 680 ns. At 700 ns SCL high and STOP setup are 4045 ns, and at 1000 ns and 0.3 VDD they are 3619 ns. With the input switching at 0.7 VDD it holds up to 1000 ns |
| 12 | 347.2 kHz | at every rise time the mode allows, up to 300 ns, at all three levels |

Tests hold the rise time of each row, and the 680 ns from both sides. So
the 99.2 kHz of CLKDIV 42 needs a bus whose SCL rises in 680 ns or less, or
an input that switches at 0.7 VDD. The smallest divider that holds up to
1000 ns is 46 (90.6 kHz), by a function of the same file that no test
holds. Run once with a 60 MHz clock, also held by no test, the same
functions give 720 ns for CLKDIV 51, the whole 1000 ns from CLKDIV 55
(90.9 kHz) and the whole 300 ns for CLKDIV 14. All of this is a model of an
RC rise with every fall ideal. No real bus has been measured.

**5, I2C read with repeated START.** Fits, as a host-driven pump. A whole
read does not fit in one program, so `programs/i2c_pump.s` does not run one.
It knows three host commands, START, STOP and "shift n bits", and the host
builds the transaction from them: four pushes and two pops for every byte on
the bus. The program was written by hand from `docs/i2c-read-brief.md`: 31
of 32 words, with no change to the instruction set or the RTL. A START works
from an idle bus and as a repeated START. Every command ends with SCL low,
so the program can wait for the host, or for room in the RX FIFO, for any
length of time without breaking the bus.

*Timing.* The SCL cycle is 14 ticks, 7 low and 7 high.

| Clock | Mode | CLKDIV | SCL | Smallest margin |
|---|---|---|---|---|
| 50 MHz | 100 kHz | 40 | 89.3 kHz | 550 ns, on data setup |
| 50 MHz | 400 kHz | 10 | 357.1 kHz | 100 ns, on SCL low and on data setup |
| 60 MHz | 100 kHz | 44 | 97.4 kHz | 267 ns, on the SCL period |
| 60 MHz | 400 kHz | 12 | 357.1 kHz | 100 ns, on SCL low and on data setup |

The margins are against the I2C specification limits, with ideal edges.
Until 12-23-2026 the program shipped with CLKDIV 36 (99.2 kHz, 80 ns on the
SCL period), and this page said that the margins hold at every SCL rise
time the specification allows. For CLKDIV 36 that is true only where the
chip's input switches at 0.7 VDD, for the reason given under row 4: a time
that starts at an SCL rise is counted from the tick that first reads SCL
high.
`tests/test_i2c_rise.py` measures the read on its RC rise, with the inputs
switching at 0.3, 0.5 and 0.7 VDD. At 50 MHz:

| CLKDIV | SCL | Every time is 50 ns inside its limit |
|---|---|---|
| 40, as shipped | 89.3 kHz | at every rise time the mode allows, up to 1000 ns, at all three levels. The smallest are SCL high and STOP setup, 4179 ns (minimum 4000), and repeated START setup, 4979 ns (minimum 4700), at 1000 ns and 0.3 VDD |
| 36 | 99.2 kHz | only up to a rise time of 680 ns. At 700 ns SCL high and STOP setup are 4045 ns, and at 1000 ns and 0.3 VDD they are 3619 ns and repeated START setup is 4339 ns. With the input switching at 0.7 VDD it holds up to 1000 ns |
| 10 | 357.1 kHz | at every rise time the mode allows, up to 300 ns, at all three levels |

Tests hold the rise time of each row, and the 680 ns from both sides. The
shipped divider went from 36 to 40 on 12-23-2026 because of this: 40 is the
smallest that holds up to 1000 ns (39 reaches 980 ns), by a function of the
same file that no test holds. Run once with a 60 MHz clock, also held by no
test, the same functions give 760 ns for CLKDIV 44, the whole 1000 ns from
CLKDIV 47 (91.2 kHz) and the whole 300 ns for CLKDIV 12. This is a model of
an RC rise with every fall ideal. No real bus has been measured.

*The START.* At a START the program lets SDA go one tick before SCL. When
the chip itself was holding SDA low, measured with a START straight after a
START, SDA has that one tick to rise: 800 ns at CLKDIV 40 and 200 ns at
CLKDIV 10. With both lines equally slow, data setup at that START is the
tick less the rise time. At CLKDIV 40 it keeps the 250 ns of standard mode
with the 50 ns up to a rise time of 500 ns, and the 250 ns alone up to
540 ns. At CLKDIV 10 it keeps the 100 ns of fast mode with the 50 ns up to
40 ns, and alone up to 100 ns. A divider does not bring this to the mode's
longest rise time: one step of CLKDIV moves it by 20 ns. The bytes were
right at every rise time. `tests/test_i2c_rise.py` states this as a measured
limit of the program, not as a claim that it meets the mode.

*Earlier versions.* The first version ran at CLKDIV 40, 11, 48 and 13 and
passed every test with ideal edges, with START hold and STOP setup exactly
on 4.0 us. With an SCL rise of 740 ns its STOP setup was 3.26 us and its
repeated START setup 4.06 us. Longer waits after the two SCL rises fixed
that. The 50 ns rule then asked for more on START hold and on SCL low. One
more tick on each let the dividers come down, and the cycle went from 13
ticks to 14. At the dividers it then had, 36, 10, 44 and 12, the current
version was faster than the first in all four cases. Since 12-23-2026 it
ships with 40, the first version's divider at 50 MHz and 100 kHz.

*What the host must do.* It runs the transaction. It pushes the commands,
pops one result for every shift, reads each ACK bit and sends the STOP
itself after a NACK. Measured over the test's five-byte read, START to STOP,
the bus carries 8.2 k bytes per second in standard mode at CLKDIV 40 (9.1 k
at CLKDIV 36) and 28 k at 400 kHz. In standard mode the host stays ahead and
the pump never waits for it. At 400 kHz the host is the slower side: the
pump spends 14 % of the read waiting in PULL with SCL low at 50 MHz, and
5 % at 60 MHz.

*Still open.* A slow rise is only modelled: as an RC curve on SCL and SDA
in `tests/test_i2c_rise.py`, and as an SCL that jumps high late in the
other tests. Every falling edge is ideal, and a late target's edges only
come late. No real bus has been measured, and the level at which the real
pad's input switches is not known: that is why the table above asks for
0.3, 0.5 and 0.7 VDD. No real device has been
read. The nearest thing is Microchip's Verilog model of the 24LC256 EEPROM,
which `test/test_i2c_eeprom.py` reads on the RTL: that checks bytes and
addressing against a device that answers 900 ns after SCL falls, and no
timing. A pump that reads SDA before it has seen SCL high used to pass every
other test. It now fails `tests/test_i2c_late_target.py`, and a chip-level
test in CI if it looks up to 5 ticks after it pulled SCL low
(`docs/decisions.md`, 12-09-2026). A pump that looks without waiting for
SCL, more than 128 ticks after it let SCL go, still passes. A target that
never releases SCL parks the pump in a WAIT until the host clears it (gap D).

*Tests.* `tests/test_i2c_read.py` runs the read against a target that can be
read, with the host paced, and checks it at the target, at the host and on
the bus with the decoder. It measures the times of row 4 plus repeated START
setup and bus free time, with ideal edges and with SCL jumping high up to
the longest allowed rise time after it is let go, and asks for the 50 ns on
each. It also covers a target that stretches the clock before a data bit, a
repeated START and a STOP, an address nobody answers, a slow host that pops
late, START twice in a row and a CLR in the middle of a transaction.
`tests/test_i2c_rise.py` holds the same times on the RC rise at the three
switching levels, from a table of claims at its top, and states the limit
of the START. A chip-level test in `test/test.py` runs the same read on the
RTL through the host port and matches the model clock for clock.
`tests/test_i2c_late_target.py` runs the read against a target that answers
late: at the longest data valid time plus the 50 ns at the four dividers, at
every time before SCL is high at CLKDIV 4 with SCL rising at once and 32
clocks slow, and at the end of an SCL low that is 512 clocks longer. A
second chip-level test runs the read at CLKDIV 10 from a target that answers
980 ns after SCL falls. `test/test_i2c_eeprom.py` runs both I2C programs on
the RTL against Microchip's Verilog model of the 24LC256: `i2c_master.s`
writes, and this pump reads 1 to 64 bytes back at CLKDIV 36 and 10, with a
current address read and the polling of a busy device. The EEPROM model is
not in the repository, and without it these tests are skipped.

**6, SPI target.** Fits, with CS used only to find the first frame.
`programs/spi_target.s` was written by hand from `docs/spi-target-brief.md`:
14 words, mode 0, most significant bit first, with no change to the
instruction set or the RTL. The controller owns CS and SCK and never waits,
so the program has no pace of its own. It runs at CLKDIV 1 with no delays
and follows the edges: it reads MOSI after each rising SCK edge and puts the
next bit on MISO after each falling one. The work between bytes is done in
the high time of a byte's last bit: push the byte that came in, fetch the
next one to send, reload the bit counter. Both FIFO instructions are
NOBLOCK, so the program never waits for the host.

*Timing.* In clocks, counted as a controller sees it: from the clock in
which an input changes to the first clock with the new level on MISO, or to
the instruction that reads an input again.

| Stretch | Clocks |
|---|---|
| SCK falling to the new bit on MISO, inside a byte | 4 |
| SCK falling to the new bit on MISO, from the last bit of a byte to the first of the next | 4 |
| CS falling to the first bit on MISO, in the first frame after a start | 6 |
| SCK rising to MOSI read | 2 |
| SCK rising to waiting for the falling edge, inside a byte | 3 |
| SCK rising to waiting for the falling edge, after the last bit of a byte | 6 |

Four clocks is the chip's reaction time (gap G), and the program adds
nothing to it. The 50 ns margin rule takes three clocks at 50 MHz and at
60 MHz, so the shortest SCK half period is 7 clocks.

| Clock | SCK | MISO before the rising edge | MOSI read before the falling edge |
|---|---|---|---|
| 50 MHz | 3.571 MHz | 60 ns | 100 ns |
| 60 MHz | 4.286 MHz | 50 ns | 83 ns |

These are the least times, also for a controller whose clock does not move
with the chip's: `test/test_spi_phase_chip.py` puts the edges of SCK at 16
places between two clocks, and MISO is there 60 to 80 ns before the rising
edge.

At a half period of 6 clocks the bytes are still right, but MISO has 40 ns
at 50 MHz. At 5 the work after a byte's last bit no longer fits in the high
time and the bytes are wrong.

*Earlier versions.* The paper estimate in this note was a reaction of about
four clocks and an SCK limit of roughly 5 MHz. The reaction is the four
clocks estimated. The limit is lower because the estimate left MISO one
clock, 20 ns, before the edge that reads it, and the margin rule asks for
three. The first version of the program had one `OUT`, reached by a jump
after the `WAIT` for the falling edge. The jump was a fifth clock on the
stretch that sets the speed, so the half period was 8 clocks, 3.125 MHz at
50 MHz. It also set X to zero, which a CLR has already done. The current
version spends that word on a second `OUT` directly after the `WAIT`, and
jumps afterwards.

*What the host must do.* Keep the TX FIFO fed and the RX FIFO emptied at
the controller's pace. With nothing queued, a slot carries the filler byte
0x00, which is X as a CLR leaves it. With the RX FIFO full, the byte is
dropped and RX_OVF is set, the transmit side carries on and the next byte
is still received. Sustained traffic is limited by the host port and not by
the program: a byte each way costs the host 392 clocks and a slot at 1 MHz
takes 400, so 64 bytes each way pass at 1 MHz with no filler and no drop.
Faster traffic lasts as long as the FIFOs do, 4 bytes each way. The program
fetches the next byte during the last bit of the one before. A byte pushed
into an empty FIFO between frames therefore goes out in the second slot of
the next frame, after one filler. A byte pushed before the first frame goes
out in its first slot.

*Still open.* The program looks at CS once. After a start it waits for CS
high and then low, and from there it counts SCK edges. A frame cut off in
the middle of a byte leaves it out of step until the host sends CLR and RUN
(gap D), and MISO is always driven, so the bus cannot be shared with a
second target. The brief accepted both limits. At 60 MHz the MISO time is
exactly the 50 ns of the rule. The bus has ideal edges and no wire or pad
delay, and no real controller has clocked the program.

*Tests.* `tests/test_spi_target.py` runs the program in the model on the
wires of a simulated controller, `Controller` in `mockingbird/spi.py`, with
the host paced. It checks four bytes each way at the host, at the controller
and on the wires with the decoder, and frames of one and two bytes. At the
half period of 7 clocks, with no gap between bytes, it measures the MISO
time and asks for the 50 ns, and it has the controller take each MOSI bit
away 50 ns before SCK falls. It also covers a clock that pauses for one
clock up to 100 us, an empty TX FIFO, a full RX FIFO, a start in the middle
of a frame, a frame cut off in the middle of a byte followed by CLR and RUN,
and 64 bytes each way at 1 MHz. `tests/test_spi_controller.py` checks the
controller and the timing measurement on hand-built waveforms. A chip-level
test in `test/test.py` loads the program and moves the bytes through the
host port, drives two frames at 1 MHz on the RTL's pins and matches MISO
with the model on every clock.

*CS lead, measured 2026-12-22.* The first MISO bit of a frame is on the pin
6 clocks, 120 ns, after CS falls. The brief's controller lets CS lead the
first rising SCK edge by a full SCK period. At the header's 3.571 MHz, a half
period of 7 clocks, that leaves the first bit 160 ns of set-up. A controller
that leads by half a period leaves it 20 ns. The bytes were still right in
the Python model, with ideal edges and a scratch controller, but 20 ns is
under the 50 ns kept elsewhere on this page. So at that rate CS has to lead
the first rising SCK edge by a full SCK period.

**7, JTAG.** `programs/jtag.s`, 10 words. OUT writes two pins at once, so
each host byte carries four TDI and TMS pairs and each byte back carries
four TDO samples. The host runs the TAP state machine. A byte is always four
TCK cycles, so a session is padded to a multiple of four with cycles in
Run-Test/Idle; mockingbird/jtag.py builds the scans and does the padding.
Measured at CLKDIV 1: TCK is high for 40 ns and low for 60 ns inside a byte,
10 MHz, and rests low between bytes; TMS and TDI move 20 ns before TCK rises
and stay for 80 ns after it. The standard gives no times, so none of these
is a limit from a source. How late TDO may come is measured too: it has to
be on the pin less than 80 x CLKDIV - 40 ns after TCK falls, which is 40 ns
at CLKDIV 1, 120 ns at CLKDIV 2 and 280 ns at CLKDIV 4, and one clock later
three of every four samples are the bit before. So "TCK can reach 10 MHz" is
true on the wires, but 40 ns is less than the 50 ns that the margin rule of
11-25-2026 keeps inside every window, even for a target with no delay of its
own. With the margin, CLKDIV 2 (5 MHz) serves a TDO that is valid within
70 ns and CLKDIV 4 (2.5 MHz) one within 230 ns. The host limits the average
to 510 kbit/s whatever the divider. The outside check is the JTAG debug
transport module of Hazard3, a RISC-V core by Luke Wren, in Verilog on the
RTL's pins (test/hazard3/, Apache-2.0, unchanged): IDCODE after a reset
through TMS and through trst_n, six instruction scans, DTMCS field by field,
writes and reads of a stand-in debug module through DMI, and BYPASS, at
CLKDIV 1 with TDO at once and 30 ns late and at CLKDIV 2 at once and 110 ns
late. With TDO 50 ns late at CLKDIV 1 the IDCODE is read wrong, in the bits
the model predicts. The target of the model tests is Claude's own jtag.Tap.
Hazard3's module is one TAP, with its own reading of Capture-IR, and
sigrok's decoder sees values and states and no times. No real part and no
cable has been on the wires and the pads' delay is not modelled, so the 40 ns
is an upper bound. The tests are tests/test_jtag.py, test/test_jtag_chip.py
and test/test_jtag_hazard3.py.

*Note, 2026-12-22.* Until today this row rested on one test in
`tests/test_probe.py`, in the model only and with no delay on TDO: "The test
shifts 16 bits through a one-bit BYPASS register model and gets them back one
TCK late." The note went on: "TCK can reach 10 MHz; the host limits the
average to 510 kbit/s."

**8, SWD.** `programs/swd.s` is the host of a Serial Wire Debug link, written
by hand from `docs/swd-brief.md`: 64 words in both pages, 6 of them `NOP`. The
host sends a count, that many raw bytes for SWDIO and a byte T. T 0 ends the
command, which is how line resets, idle cycles and the wake-up sequences go
out. T 1 makes the last byte the request of a read and T 5 that of a write
(the program takes any T from 2 up as a write). Then the engine runs the
packet: it lets go of SWDIO, gives the turnaround cycle, reads the three
acknowledge bits and pushes them, and decides by itself what follows: 32 data
bits and the parity bit read and pushed, the host's five bytes sent, or, after
WAIT or FAULT, the six bytes of a write thrown away. A read that got OK is 46
rising edges of SWCLK and a refused packet 13, and packets follow each other
with no idle command between them. Gaps B and I show: the host computes and
checks every parity bit, and the acknowledge and the parity bit each travel as
a whole byte. At CLKDIV 3 the chip sends at 4.17 MHz, with SWCLK low for 60
ns, and reads at 1.67 MHz, taking a target's bit 500 ns after the edge it
answers and 100 ns before the bit's own edge. It lets go of SWDIO 120 ns
before the turnaround edge and drives it again 780 ns after the target's last
edge. The limits these are held to are Arm's DSTREAM table with 50 ns to spare
and a target that answers up to 400 ns late; the 400 ns is Claude's choice,
not a figure from a standard. The session still passes with the simulated port
480 ns late. Overrun detection and multi-drop are not supported. The simulated
port is Claude's own; the outside checks are OpenDAP, which its readme calls
early work in progress, and sigrok's decoder, which sees values and not edge
counts or times. No real microcontroller has been on the wires. The tests are
tests/test_swd.py, tests/test_swd_device.py, test/test_swd_chip.py and
test/test_swd_opendap.py.

*What was awkward.* The main difficulty was fitting conditional protocol handling into two 32-word pages with page-local jumps. This required explicit return dispatch, register reuse and instruction padding to align the page transitions. No ISA or RTL changes were necessary.

*Note, 2026-12-21.* On paper this row read: "The same pump idea should work:
the clock is the host's and can stop at any time. The data pin changes
direction inside a packet, parity has to be computed by the host, and the
3-bit acknowledge is checked by the host between packets. Expected to need 15
to 20 words. Not tried." The verdict was "fits awkwardly, as a host-driven bit
pump".

**9 and 10, PS/2.** `programs/ps2_rx.s`, 14 words, waits for each falling
clock edge from the device and reads a bit. tests/test_ps2.py drives it from
a simulated device at the corners of the protocol, with the times of Adam
Chapweske's description: the clock at 16.7 kHz, at 10 kHz and lopsided at
12.5 kHz (30 or 50 us high, 30 or 50 us low), DAT moving 25 us and 5 us
before the falling edge, frames 50 us apart and 5 ms apart. Every corner is
read. Measured at CLKDIV 50: the program takes DAT 1.00 to 1.98 us after the
falling edge, which leaves 33 us before a device may move it. The tick does
not have to be 1 us: every corner is still read at CLKDIV 750, a tick of
15 us, and CLKDIV 751 loses frames at 16.7 kHz, because the program needs
four ticks from one falling edge to the next high time. At CLKDIV 50 it
follows a device outside the standard up to 250 kHz. A full RX FIFO keeps 16
bytes, drops the 17th with RX_OVF set, and the program keeps its place.

The shortfalls, each stated by a test. A frame with a wrong parity bit, or
with a stop bit of 0, is pushed like a right one: this program looks at DAT
in neither bit. The second program, below, checks both. The program
counts the edges inside a frame and has no timeout (gap D). After one lost
clock edge it looks for start bits inside the frames. It does not notice that,
and pushes a wrong byte for each frame, which the host cannot tell from a right
one: for all 11 that the test goes on for, with 2 ms of idle line among them.
It is back in step after a frame that has only 1s from the bit it looks at to
the end. That takes ten frames on average with bytes at random and 17 with the
codes of typed letters, both in scratch runs, and while one byte repeats it
never happens, unless the byte is FF. A CLR on an idle line brings it back at
once. A pulse of 2 us on CLK inside a frame counts as an edge and costs that
frame. The program drives no pad, so it cannot hold the device off or send to
it.

*The inhibit, 12-28.* After a byte a PC can hold CLK low for a while, so that
the device waits with the next one. If CLK had risen by then, that is one more
falling edge, with DAT high. Until 12-28 both receivers counted it as the start
bit of the next frame. The PC in the recording below does it after every byte,
and of that they read the first byte and lost their place. Claude found this
when it played recordings of real devices to the receivers. Now they look at
DAT after the edge that should begin a frame, and pass over it when DAT is
high: one more JMP PIN in each. sigrok's ps2 decoder has the same rule.

The recordings are two files of the sigrok project, a keyboard on a PC and one
with a host that only listens, 18 bytes each (tests/recordings). Both programs
read all of them: the bytes that sigrok's own tests have for these files. IBM's
book on the PS/2 (1991) has the PC begin the pulse more than 0 and up to 50 us
after clock 11; in the recording it comes 0.7 us after CLK rose and lasts 240
or 505 us. tests/test_ps2_inhibit.py goes through these times, through more
than one pulse, every alignment to the tick and the largest CLKDIV. It also
compares what each program reads of lines with faults to a rule: an edge with
DAT high begins no frame, eleven edges from one with DAT low are a frame, and
the program that checks the stop bit waits after a 0 there. Two shortfalls
follow from the rule, each stated by a test. A frame that the PC cuts short is
read wrong together with its repetition, or twice when it is cut after the
tenth edge, and it can cost the place. And a byte that the PC sends to the
device is read as a frame; that costs the place if the PC moves DAT less than 2
us after CLK falls and bit 0 is a 1.

On the RTL, test/test_ps2_chip.py reads four frames, three at 16.7 kHz and
one at 10 kHz, DAT at its latest in one and at its earliest in another, and
the bytes are the model's.
sigrok's ps2 decoder reads the wires of three of them. One has the wrong
parity bit: sigrok prints "Parity error" and the chip pushes the byte. With
PS/2 the chip only listens, so sigrok reads the test's device and not the
chip; what the check shows is that an outside decoder finds the same byte
and the same parity on the wires that the chip then pops.
test/test_ps2_inhibit_chip.py plays the first key of the recording with a PC to
both programs at once, and each pops 1c f0 1c; its second test has the lost
clock edge of the next paragraphs. Both whole recordings were played to the RTL
once, on 12-28, and all 18 bytes of each came out right. The device
and the decoder of the model tests are Claude's own and the times are
Chapweske's; IBM's book has the same ones for a frame. No keyboard or mouse has
been on the chip's pins. Host to device is the third program, at the end of
this note.

`programs/ps2_rx_parity.s`, 32 words, one full page, added on 12-27 by Claude,
is the same receiver with the parity bit and the stop bit checked in the
engine. JMP PIN looks at DAT one tick after the IN that stored the bit, and the
bit loop is there twice: the engine is in the first copy while the ones so far
are even in number and in the second while they are odd, so after eight bits
the copy it is in says which parity bit is right. A frame with the wrong parity
bit or a stop bit of 0 pushes nothing, and the host is not told. After a wrong
parity bit the next frame is read as usual. tests/test_ps2_parity.py sends all
256 bytes good, with the wrong parity bit and with a stop bit of 0, and mixes
good and wrong frames at every corner of the table: exactly the good ones are
popped. The second look costs range: the JMP takes DAT up to three ticks after
the falling edge and the device may move it 35 us after that edge, so the
largest CLKDIV is 583 (584 reads frames wrong at 46 of 585 alignments) where
ps2_rx.s reaches 750. On the RTL, test/test_parity_chip.py sends a good frame,
one with the wrong parity bit and a good one: the host pops two bytes, as the
model does, and sigrok's ps2 decoder prints "Parity error" for the one in
between.

*The wait, 12-28.* This program can notice a lost clock edge: the eleventh edge
that it counts is then the start bit of the next frame, a 0 where the stop bit
should be. After a stop bit of 0 it waits for an idle line, DAT high for 1201
ticks or 1.2 ms, before it looks for a start bit again. Within a byte DAT is
high for ten bits at most, FF with its parity bit and stop bit, and that is 1
ms at the slowest clock of figures 6 and 7 in IBM's book. The wait is sound for
a CLKDIV of 42 to 181, and the tests hold both ends: below, it is shorter than
those ten bits; above, a start bit of 40 us fits between its last two looks.
The price is four words and every frame, good ones too, that comes after a stop
bit of 0 before DAT has been high for 1.2 ms. The protocol allows the next frame
50 us after the last, and every start bit begins the 1.2 ms again: a device that
sends frame after frame without such a pause is not read at all until it makes
one, or until a CLR. A test has seven good frames, 50 us apart and 300 us apart,
all lost. In the two recordings of keyboards in tests/recordings DAT is high
before every frame for 1.78 ms or more with a PC and for 2.28 ms or more
without, which a test holds. That is two recordings with keys typed by hand,
and no promise of the protocol. Without the wait the change for the
inhibit would have cost more. Until then the program pushed nothing at all after
a lost edge until a CLR; with that change alone it comes back into step by
itself, and pushes wrong bytes on the way. One lost edge in each of 1,100 lines
of 30 frames, with a host that only listens. The lines are not recorded:
`verification/ps2-lost-edge/lost_edge.py` makes them up and says by which rules,
results.txt beside it has every number, and tests/test_lost_edge.py holds a
short run of it. A line ends 24 to 26 frames after the lost edge:

| Line | Until 12-28 | The inhibit alone | With the wait |
|---|---|---|---|
| Typed letters | silent to the end of the line | 16.4 frames lost and 2.8 wrong bytes on average; in 16 % of the lines not back when the line ends | 2.0 frames lost, a wrong byte in 1 % of the lines |
| One key held | silent to the end of the line | not back while it repeats, wrong bytes in 56 % of the lines | back after 2 frames; in 5 % of the lines not while it repeats, with wrong bytes |
| A mouse, three bytes at a time | silent to the end of the line | 11.1 frames lost and 2.2 wrong bytes on average; in 1 % of the lines not back when the line ends | 3.0 frames lost, a wrong byte in 2 % of the lines |

With a PC that holds CLK low after every byte the wait changes nothing. The
pulse is then the eleventh edge of a frame that lost one, with DAT high as for a
stop bit, and the program stays in step. Of 1,100 such frames of typed letters,
the lost edge one of the ten after the start bit's, it dropped 47 %, pushed 32 %
right and 21 % as a wrong byte. With the start bit's edge among the lost ones it
dropped 49 %, pushed 27 % right and 20 % as a wrong byte, and in 4 % more than
that one frame went wrong.

What is left: a wrong byte that fits its parity and stop bit, which the host
cannot tell from a right one. That is the 21 % above. It is also an edge that
is lost at the start bit itself, where the first 0 after it is taken for the
start bit: for 127 of the 256 bytes it goes on for as long as the same byte
repeats. On the RTL, test/test_ps2_inhibit_chip.py leaves out one edge of the
second of five frames: with an idle line after the third, this program reads
the first, the fourth and the fifth, and ps2_rx.s pushes three wrong bytes
after the first.

`programs/ps2_rx_timeout.s`, 32 words, one full page, added on 12-30 by Claude,
is a third receiver, for a line on which a clock edge can be lost. It checks the
parity bit and the stop bit as ps2_rx_parity.s does, and it looks at the time
between the clock edges of a frame, which the other two do not. JMP PIN looks at
CLK every 2 ticks, with a count in Y. CLK high for more than 72 ticks inside a
frame is a lost edge: the protocol's longest high time is 50 us, and a lost edge
leaves 90 us or more. CLK low for more than 78 ticks after one of the first ten
edges is a host that stops the device: the frame is dropped, and the one that
the device sends again is read. The parity goes through the CRC register, which
with POLY 1 is one bit that turns over with every 1, since JMP PIN is not free
for DAT here. After every fault the program waits for an idle line, CLK high for
86 ticks, where ps2_rx_parity.s waits only after a stop bit of 0, for DAT high
for 1.2 ms. The limits fit the protocol's table for a CLKDIV of 36 to 62, and
the tests hold both ends: at 35 a clock that is high for 50 us is taken for a
lost edge, at 63 a lost edge can pass.

What it buys, measured in tests/test_ps2_timeout.py. In the two recordings each
of the clock edges that the keyboard makes, eleven in each of 18 frames, was
taken out in turn: the program loses the frame without the edge and no other,
at every place of both recordings, and pushes nothing wrong. With a PC, whose
pull on CLK after the frame is one more edge with DAT high, a receiver that
counts edges takes that for the eleventh and pushes a wrong byte when the
parity fits; this one has dropped the frame by then. What the other two do with
a lost edge is in verification/ps2-lost-edge.

What it costs. After a fault, frames with CLK high for less than 86 us between
them are lost until a longer pause, and the protocol allows 50 us; below 72 us a
wrong byte can be pushed as well, when the parity fits a frame read from the
wrong place. When the edge of a start bit or of the stop bit is lost, the fault
shows only at the end of the frame, and the next frame is read when CLK was high
for 160 us before it. And the program does not time CLK low after the eleventh
edge: a host that stops the device while CLK is high before that edge is not
seen as one. Its pull is the eleventh edge, so the byte is pushed, and pushed
again when the device sends it once more; with a parity bit of 0 still on DAT
the frame counts as a wrong one and the second copy is lost in the wait, so the
byte is not pushed at all. Seven tests named test_shortfall_ state these. The
range of CLKDIV is narrow where ps2_rx_parity.s reads frames up to 583, and for
another tick the three counts in the program change with it. On the RTL,
test/test_ps2_timeout_chip.py has the first key of the recording with a PC, as
sigrok's ps2 decoder reads the pins, a lost edge at each of the eleven places,
and wrong frames with a frame that the host cuts short. Not shown: no keyboard
or mouse has been on the chip's pins, the lost edges are ones that we took out
and not ones that a device lost, and the program has not run on the same wires
as ps2_tx.s, so its header's advice to CLR it after each byte sent is from the
other two receivers.

`programs/ps2_tx.s`, 32 words, added on 12-27 by Claude, is host to device. The
host pushes a byte. The program holds CLK low for 115 us, pulls DAT low, which
is the start bit, lets CLK go and then follows the device's clock: it puts each
bit on DAT one to two ticks after a falling edge, the parity bit two to three,
and the device takes it at the rising edge. Both wires are open drain on two
bidirectional pads, through the direction bits. The parity bit is made in the
engine: after each rising edge JMP PIN reads DAT back through the pad, and X is
inverted for every 1, so X is 0 after an even number of ones, where odd parity
sends a 1. After the stop bit the program reads the device's acknowledge and
pushes 0x00 or 0x01, so the host learns of a device that did not take the byte.
tests/test_ps2_tx.py runs it against a device by Claude (mockingbird/ps2.py,
checked on a host written out by hand) that clocks, takes the bits at its rising
edges and reports a request shorter than 100 us or a DAT that moves while CLK is
high: all 256 bytes, the four corners of the clock with the device starting 100
us and 1 ms after the request, a device that does not acknowledge, and no
device. Measured at CLKDIV 50 over all 50 alignments: DAT moves 52 to 151 clocks
after a falling edge, which leaves the fastest device 26.98 us before it takes
the bit. The program works from CLKDIV 44 to 361, with every alignment of all
four corners run once at both ends: below, the request is shorter than 100 us;
above, the first bit is late for a device that starts 100 us after the request.
The shortfalls, each stated by a test. The program waits for the device's clock
with no time limit (gap D): with no device it stays in its WAIT with DAT held
low until a CLR. And a receiver on the same wires hears the byte that is sent.
Since 12-28 `programs/ps2_rx_parity.s` passes over the request, reads the byte
as a frame, drops it at the acknowledge, a 0 where the stop bit is, and waits
for an idle line: an answer that begins within 1.2 ms after the acknowledge is
lost. When bit 0 of the byte is a 1, the receiver can see it where it looks for
the start bit, in 10 of 25 places of the edge in the two programs' ticks, and
then it has lost its place: it loses the first byte of the answer whenever it
comes, and `programs/ps2_rx.s` pushes wrong bytes. So the host still has to CLR
the receiver after each byte it sends; two tests show it with the CLR and
without. On the RTL, test/test_coding_chip.py sends two bytes to the device,
which acknowledges the first and not the second: the host pops 00 and 01, every
pad is the model's on every clock, and sigrok's ps2 decoder reads the first byte
from the wires with "Parity OK". To keep the gate-level run short the device
there clocks at 10 us high and 10 us low, three times faster than the protocol
allows. The device is Claude's own, and no keyboard or mouse has been on the
wires.

*Note, 2026-12-22.* Until today row 9 rested on one test in
`tests/test_probe.py`, in the model only: "The test sends three scan codes
at 12.5 kHz and receives them." The two shortfalls it named were the skipped
parity bit and the lost clock edge.

**11, CAN.** The bit rates divide exactly and the byte rate is within the
host's reach. A full node is still out of reach. It must compute a 15-bit CRC,
and the engine has no XOR; and it must acknowledge a frame one bit after its
CRC, which only a program that had checked that CRC could do. What fits is a
transmitter and a listener, added on 12-27 by Claude, with the CRC left to the
host.

`programs/can_tx.s` fills both pages, 64 words. The host pushes the bits of a
frame from the first identifier bit to the last CRC bit, not stuffed, and pops
one byte for each frame. The engine does the rest at 25 ticks a bit, 1 Mbit/s
at CLKDIV 2. It waits until the bus has been recessive for 11 bit times and
sends the start bit. For the stuffing, Y counts how many equal bits may still
follow: before each bit, JMP PIN reads the level of the bit before it from the
bus and the bit test of row 18 reads the one that comes next, and after five
equal bits the program sends the other level for one bit time without taking a
bit from OSR. At tick 18 of every recessive bit it looks at the bus, and a
dominant level there ends the frame within that bit. That is how it loses an
arbitration: the host pops 0x01 and sends the frame again. After the CRC
delimiter it reads the ACK slot and pushes 0x00, acknowledged, or 0x80, not.

`programs/can_rx.s`, 26 words, drives nothing. It syncs on every edge from
recessive to dominant, in a loop of two JMPs like row 20's receiver, and pushes
the bits of the bus as they are, eight to a byte, with 0xFF after a frame: the
end of a frame is eight recessive bits in a row, which no frame has inside. The
host takes out the stuff bits and checks the CRC; mockingbird/can.py does both.

tests/test_can.py runs the programs on a bus with nodes by Claude
(mockingbird/can.py), which check stuffing, form and CRC of every frame and
acknowledge only a right one. The CRC function is held to the check value of
CRC-15/CAN, 0x059E, and the node to frames written out by hand. The
transmitter's pad is the stuffed frame on every clock for 37 frames at CLKDIV
2, among them identifier 000, eight bytes of 00 and of ff and two with a stuff
bit after the last CRC bit, and for six more at each of CLKDIV 4, 8 and 16.
Measured: the start bit comes 555 to 560 clocks after the bus went recessive,
where 11 bit times are 550, and the ACK slot is read at one clock, clock 31 of
its 50. When a node starts 1 to 9 clocks before the program, both send in the
same bit: with the lower identifier the program's frame goes out and the node's
follows, and with the higher one the program stops at the first bit that
differs and the node's frame is unharmed. Two engines contend the same way. The
listener reads 50 frames three bits apart, acknowledged or not, with a paced
host and no overflow, and starts on a frame once the bus has been recessive for
547 to 552 clocks. Measured with frames built to go as long as a frame can
without a sync edge, at every alignment: it follows a sender 2 % either way, 49
to 51 clocks a bit at CLKDIV 2, 98 to 102 at CLKDIV 4 and 195 to 204 at CLKDIV
8, pinned from both sides at CLKDIV 4.

The shortfalls. The CRC is the host's. Nothing on the chip acknowledges a frame
or sends an error frame, so two of these chips alone cannot talk: some other
node has to acknowledge. The transmitter does not check its dominant bits and
does not send a lost frame again by itself. The host has to push the bytes of a
frame in time; when they run out inside a frame the program ends the frame
there and lets the bus go, by a test. The listener gives no time stamps and
does not push the last bits of a frame, which are all recessive.

On the RTL, test/test_can_chip.py puts three engines and a node on one bus. Two
transmitters start in the same bit with identifiers 154 and 155; the second
loses at the last identifier bit, pops 01 and sends its frame again when the
bus is free; the node acknowledges both; the listener's host reads both frames;
and every pad is the model's on every clock. sigrok's can decoder reads the
three frames on the bus, identifier, length, data, CRC bits and ACK slot, with
no warning; it does not check the CRC, which the node does. The bus is made by
the test from the pads, as transceivers would make it. No transceiver and no
CAN controller has been on the pins.

**12, Low-speed USB.** The bit rate works (33 clocks per bit, +1.0 %; exact at
60 MHz). A device or a host is still out of reach. The CRC cannot be done in
the engine, which has no XOR, and the page asks for exactly that work to be on
the chip. And an answer is due 7.5 bit times after the packet before it, and
the host gives up after 18, which is 600 clocks: too short for the host to pop
a packet and push a reply at 196 clocks a byte. What fits is a transmitter of
packets and a listener, added on 12-27 by Claude, with the CRCs left to the
host.

`programs/usb_tx.s` fills both pages, 64 words. The host pushes the bits of a
packet from the SYNC to the last CRC bit, and the engine does the rest at 33
ticks a bit with CLKDIV 1. A 1 leaves the lines as they are and a 0 swaps them:
the bit test of row 18 reads the bit, JMP PIN reads D+ back from its pad to
know which way, and an OUT of two bits to the two pads moves both lines in the
same clock. Y counts the 1s that may still follow before a stuffed 0. After the
last bit both lines go low for two bit times, then J for one, then both pads
are let go. OUT takes its bits from OSR, where the packet is, so the packet
waits in ISR meanwhile: the loop is 32 words and all four registers are in use.

`programs/usb_rx.s`, 32 words, drives nothing: its first word lets go of both
pads, which keep their direction from an earlier program, and counts on the 0s
that CLR leaves in OSR. It syncs on every edge of D+, in a loop of JMP PIN after
a J and one of JMP !PIN after a K, reads both lines in every bit to see the end
of a packet, and pushes the level of D+ in each bit time, eight to a byte, with
a 0x00 after a packet. The host undoes the NRZI coding and the stuffing and
checks the CRC; mockingbird/usb.py does all three. D+ alone does not show which
of the last levels were still bits; a packet is whole bytes, and the host finds
its end by that.

tests/test_usb.py holds the transmitter to the line states of each packet on
every clock, for 38 packets put in the FIFO with RUN = 0 and for 38 pushed by a
paced host back to back: tokens, data packets up to 8 bytes, the three
handshakes, among them eight bytes of ff, which stuff the most, and a packet
with a stuffed bit after its last bit. The CRC functions are held to packets
that every bus trace shows (2D 00 10, C3 80 06 00 01 00 00 40 00 DD 94) and to
the examples of the USB-IF's paper on its CRCs. Measured: between two packets
the lines are idle for 76 clocks, 2.3 bit times, where the standard asks for
two. The listener reads 68 packets two bit times apart from a sender at 1.5
Mbit/s, with a paced host and no overflow. Measured at every alignment, with
packets that hold the lines for seven bit times, the longest a packet can: it
reads a sender whose bit is 32.0 to 34.5 clocks, pinned from both sides, where
the standard's is 33.3 and a low-speed sender may be 1.5 % off, 32.8 to 33.8.
That is with every edge on time. The standard also has a receiver take edges
that are early or late: a device's 75 ns from one edge to the next, a hub's
port 152 ns. With every second edge moved by 75 ns the listener reads 32.625 to
34.0 clocks, the whole of the standard's range; with 152 ns it reads 33.0 to
33.75, and loses packets from a sender more than 1 % fast or 1.25 % slow. Both
are pinned from both sides. So it is as good as a device's receiver and not
quite as good as a hub's port. With both programs on the same two pads, the
listener reads forty packets of the transmitter, and a SETUP stage: a token and
the GET_DESCRIPTOR request from the transmitter and an ACK from another sender.
sigrok's usb_signalling and usb_packet decoders read that stage from the lines;
usb_packet computes CRC5 and CRC16 itself and reports no error.

The shortfalls. The CRCs are the host's. Nothing answers a packet, so this is
packets on the wire, not a USB device or host. The host has to push the bytes
of a packet in time, 196 clocks a byte where a byte lasts 231 on the line, so
it cannot pop between pushes; when the bytes run out inside a packet the
program ends the packet there with a proper end of packet, by a test. The
listener starts only after D+ has been low for 8 bit times. Beyond the limits
above a packet can be read wrong and still have a right CRC: of 268 packets
read wrong, 14 were a data packet of eight bytes of ff that came out as one of
two. A host that knows how long the packet should be sees that. The pads' edges
are faster than the 75 to 300 ns of a low-speed driver, and nothing here has
checked the lines electrically.

On the RTL, test/test_usb_chip.py runs both programs on pads 8 and 9: an OUT
token with a stuffed bit and an empty DATA1 from the transmitter, an ACK from
another sender four bit times later, and the listener's host reads all three in
16 bytes; every pad is the model's on every clock, and sigrok's two decoders
read the three packets from the lines. No USB device, host or transceiver has
been on the pins.

**13, 10 Mbit Ethernet.** On paper this row said that the frames do not fit. At
50 MHz half a bit is 2.5 clocks. At 60 MHz it is 3, but the encoder of row 20
needs 8 ticks for it, and the host port brings 0.3 MB/s where the line takes
1.25. These figures are right and the conclusion was wrong. It counted on one
engine, and on a FIFO that is empty when the frame begins.

`programs/eth_tx.s`, 54 words, added on 12-28 by Claude, is for a chip clocked
at 60 MHz and takes all four engines. Two of them take turns on the pin: one
writes the first half of every bit, which is its inverse, and 3 clocks later
the other writes the second half, the bit itself. The other two only pass bytes
on, so with the links the FIFOs are one queue. The host stops the sender,
pushes the length N and 81 bytes into the chip, starts the sender and goes on
pushing, a byte every 196 clocks, while the line takes one every 48. That lasts
for 108 bytes from the destination address to the end of the check sequence,
and for 81 when the host pushes nothing after the start. The chip makes the
preamble, the start of frame delimiter, the Manchester code, the 300 ns of high
that end a frame, and an enable for a line driver. Between frames one engine can
be started at another word, where it sends the link pulses, 15.98 ms apart.

tests/test_eth_tx.py compares both pins on every clock with the line that
mockingbird/ethernet.py builds from the definition; that file is held to a
published check value and to half bits written out by hand. The frames are
seven of 64 bytes, an ARP request, all zeros, all ones, one like a preamble,
one like a delimiter and two that end with a 0 and with a 1; two in a row; and
one of 108 bytes. One of 109 breaks off, because its last byte is not there in
time. A host that is too slow stretches half a bit, and the frame after that
one is whole again. On the RTL, test/test_eth_tx_chip.py sends a link pulse and
frames of 64 and 108 bytes through the host port at its fastest: the line is
the definition's and every pad the model's on every clock, and sigrok's ook
decoder, set to Manchester, reads every bit after the first.

`programs/eth_rx.s`, 32 words, added the same day by Claude, receives, on one
engine. It waits until the line has been low for 18 clocks, takes 0 1 1 for the
end of the start of frame delimiter, without asking for all eight bits, and then
times every byte from one edge, the one in the middle of its first bit. The
other seven bits are read at fixed clocks after it, and between two bytes the
program looks for the next one, so a sender's clock that is a little off does
not add up over a frame. The other three engines hold the same words and make
the queue longer. The line still brings a byte in 48 clocks and the host port
takes one in 196, so frames end at 150 bytes, and at 115 when the host begins to
pop only after the end. The host knows that a frame is over when a POP finds
nothing. It then pushes one byte, and the program listens for the next frame.
That POP comes late, by 2.5 us for each byte of the frame, because the host is
slower than the line: the chip hears a frame that begins 168 us after the end of
one of 64 bytes, or 380 us after one of 150, and loses one that begins earlier.
With two bytes pushed ahead it hears two frames 9.6 us apart, but their bytes
come in one piece, 157 at most, and nothing marks where the first ends.

One chip is a whole port with both programs, one direction at a time. Engine 0
has the receiver. The other three have the sender's words, of which two pass
bytes on and one sends link pulses while the chip listens. START and LINK turn
the chip round, and nothing is loaded again. START counts from the next CLR, so
the host writes it ahead, and the turn itself is 5 frames of its port to send
and 4 to listen, 16 and 13 us. Such a port takes frames of up to 107 bytes in
and sends up to 108. After a frame of its own it hears one that begins 15.5 us
after the driver went off. Two frames may be 9.6 us apart, so an answer that
comes at once is lost.

How far an edge may be off its place decides whether a real line can be read.
tests/test_eth_rx.py moves every edge of a frame, in five patterns, at 24
places between two clocks and with the sender's clock 300 ppm off either way.
At 8.2 ns every frame is read, at 8.4 ns some are not. More is not possible at
60 MHz for a program that takes its time from one edge: the chip sees that edge
up to a clock late, so a reading falls 16.7 to 33.3 ns into a half bit of 50,
and that edge and the one next to the reading may be off by 16.7 ns together.
The receiver test of the UNH InterOperability Laboratory, which quotes clause
14.3.1.3.1 of the standard, allows 13.5 ns for each edge, so this receiver
falls short of it. For a sender the same suite lets two edges that should be 8
bits apart be 11 ns off at the end of the standard's model of a cable (test
14.1.10); the program takes 16.4 ns between two edges. A sender whose clock is
further off takes from the same margin: at 0.5 % 6 ns are left for the edges,
at 1 % 4 ns and at 2 % 0.3 ns.

The other tests of the receiver: seven kinds of frame at every twelfth of a
clock, a line that opens anywhere in the first 30 bits, a first bit that is
wrong, as the data sheet of a transceiver (ML4658) allows, the wrong preambles
and delimiters of the UNH laboratory's MAC test suite (4.1.7 and 4.1.9), link
pulses of 20 to 500 ns, a start inside a frame, a line that breaks off in any
half bit, up to 7 bits left over at the end (4.1.8 there), the longest frames
with the host at any place, and what follows a frame that came in, with the 168
us held from both sides. tests/test_eth_port.py turns one chip round, lets one
chip hear another, holds the 15.5 us from both sides, takes two frames in
without a turn and gives up a frame. On the RTL, test/test_eth_rx_chip.py takes
in a frame of 150 bytes, and in a second test one chip gets an ARP request and a
ping and answers both. From the fifth bit on, every edge that comes in is moved
by 8.2 ns. The test makes the answers, as a host would; the chip carries them.
Every pad is the model's on every clock, and sigrok's ook decoder reads all five
frames from the lines. Of 157 versions of the receiver with one fault 147 are
caught.

The clock. The chip is constrained and signed off at 50 MHz. The slow corner of
its layout is 88.05 MHz (GitHub run 52336112353). Nothing has run at 60 MHz
yet, neither at gate level nor on a board. At 50 MHz the same words make 8.3
Mbit/s, which is no Ethernet. A trial by Claude, not in the repository, had
halves of 60 and 40 ns there, with every edge 5 ns off its place: a chip-level
test sent frames of 64 and 92 bytes.

The shortfalls. A frame of the standard can have 1518 bytes, and here one that
goes out has 108 at most and one that comes in 107, or 150 without the sender.
That is enough for an ARP request and for the ping of Linux in its default size,
102 bytes. The check sequence is the host's in both directions: it has 32 bits
and the CRC register of an engine 16. The receiver takes 0 1 1 for the
delimiter, so a preamble with 0 1 1 in it can lose the frame, and a frame
without a delimiter is dropped only by the host's check of the check sequence.
Up to 7 bits too many at the end come as one more byte. Frames of less than 64
bytes, and what is left of one that breaks off, are passed on, where a receiver
drops them: that is the host's too. After a frame that came in the chip does not
hear until the host has popped it all, 168 us after 64 bytes, where the next
frame may come after 9.6. A port does not hear while it sends or turns round,
nor for 15.5 us after its own frame, and it does not notice a collision. The
host has to wait until a frame is out before it pushes the next; filling the
chip then takes longer than the 9.6 us that have to be between two frames. The
three pins are logic levels: a port needs a line driver, a line receiver and a
transformer, and no other port has seen a frame or sent one. The standard, IEEE
802.3, was not read; mockingbird/ethernet.py says where its numbers come from.

The link pulse alone fits at 50 MHz. `programs/link_pulse.s`, 8 words, added on
12-27 by Claude, sends a pulse of 5 clocks, 100 ns, every 803,020 clocks, 16.06
ms, where clause 14 of IEEE 802.3 asks for 16 ms, 8 ms more or less. The wait
is two counters, one inside the other, and MOV X, ~NULL loads the 255 that SET
cannot. tests/test_link_pulse.py measures three pulses in the model. On the
RTL, test/test_coding_chip.py runs the first pulse and 0.7 ms of the wait,
equal to the model on every clock; a whole period would be 16 ms of simulation.
No link partner has seen the pulse.

**14, WS2812.** Fits. `programs/ws2812.s` was written by hand from
`docs/ws2812-brief.md`: 8 words, with no change to the instruction set or the
RTL. Each bit is split into three stretches: always high, then the level of
the data bit itself, then always low. OUT to a pin supplies the middle
stretch, so the program never has to branch on a data bit. The main
difficulty was the byte boundary, where the jump, the PULL and the counter
reload add three ticks to the low time.

*First version.* CLKDIV 5, 100 ns ticks, delays 3, 3 and 1. It passed both
tests, but the three boundary ticks filled the 300 ns low window completely.
All four low times sat exactly on a datasheet limit: zero margin. No delay
choice at that tick does better.

*Current version.* CLKDIV 2, 40 ns ticks, delays 9, 9 and 8.

| Stretch | Time | Datasheet window | Margin |
|---|---|---|---|
| High, bit 0 | 400 ns | 250 to 550 | 150 ns |
| High, bit 1 | 800 ns | 650 to 950 | 150 ns |
| Low after a 0, inside a byte | 800 ns | 700 to 1000 | 100 ns |
| Low after a 1, inside a byte | 400 ns | 300 to 600 | 100 ns |
| Low after a 0, at a byte boundary | 920 ns | 700 to 1000 | 80 ns |
| Low after a 1, at a byte boundary | 520 ns | 300 to 600 | 80 ns |

The worst case is 80 ns, the most this eight-word structure reaches at any
CLKDIV. The times were measured in the model, and a run on the RTL through
the host port gave the same six values.

*What the host must do.* Three different numbers answer three different
questions.

- **Consumption rate: one byte per 486 clocks.** A bit is 30 ticks and a
  byte is 243 ticks, which is 486 clocks, 9.72 us, 102.9 kB/s. This is what
  the engine takes when a byte is always waiting, and what the host must
  average over a frame. A host at least this fast leaves the timing in the
  table untouched. The fastest legal host is 2.48 times faster.
- **Lateness of a single byte: 4 clocks.** If the FIFO is empty when the
  engine reaches PULL, it waits with the line low, and every tick of waiting
  adds 40 ns to that one boundary gap. Two ticks, 4 clocks, use up the 80 ns
  margin, and a third leaves the datasheet window. A measured passing limit
  of 490 clocks per byte is this rule and nothing more: a host that delivers
  every 490 clocks into an empty FIFO is 4 clocks late on every byte, so
  every boundary sits on its limit with zero margin. It is 486 plus the
  margin, not a second rate to design for. The lateness does not add up along
  the frame, because the engine waits and its schedule slips with the host's.
  The frame just takes longer.
- **FIFO depth: slack that a slow host uses up.** Bytes already in the FIFO
  absorb lateness. A full FIFO holds 4 x 486 = 1944 clocks, 38.9 us, of
  data, so one host pause of that length is safe. Measured, a pause from a
  full FIFO passes up to between 2113 and 2301 clocks, depending on where in
  a byte it begins. A host that is slower than 486 clocks per byte for a
  whole frame drains this slack byte by byte and then falls under the
  single-byte rule. With 4 bytes pushed before RUN, the slowest uniform host
  that passes is 669 clocks per byte for a 12-byte frame, 559 for 24, 512
  for 60 and 494 for 180. Without that head start it is 490 at any length.
  For long frames only the average rate counts.

*Still open.* The program is tied to a 40 ns tick, which a 60 MHz clock
cannot produce, so at 60 MHz the delay fields need retiming. Nothing else can
run while a strip is being driven. No real LED has been driven.

*Tests.* `tests/test_ws2812.py` asks for 50 ns of margin with the host keeping
up. `tests/test_ws2812_long_frame.py` sends 180 bytes with the FIFO full and
pushes refused. `tests/test_ws2812_starvation.py` pins the single-byte rule:
it passes at 490 clocks per byte and is rejected at 491. A chip-level test in
`test/test.py` runs the program on the RTL through the host port, and CI runs
that same test on the gate-level netlist.

*Which datasheet, measured 2026-12-22.* "The datasheet" in row 14 and in this
note is Worldsemi's first WS2812B datasheet, whose drawing is dated
9-Apr-2013: 0.4 us high for a 0, 0.8 us high for a 1, 0.85 us low after a 0
and 0.45 us low after a 1, each 150 ns either way, and a low of more than
50 us to latch. In the Python model the program is high for 400 ns in a 0 and
800 ns in a 1, low after a 1 for 400 ns inside a byte and 520 ns at a byte
boundary, and low after a 0 for 800 and 920 ns. Every one of these is 80 ns
or more inside that datasheet. Two other datasheets are not met. Worldsemi's
WS2812B-V5 datasheet (2019; the WS2812B-V5/W datasheet of 2022 gives the same
times) asks for 220 to 380 ns high in a 0 and for 580 ns to 1 us for each of
the other three: the program's 0 is high 20 ns too long, and its low after a
1 is 180 ns too short inside a byte and 60 ns too short at a byte boundary.
The datasheet of the original WS2812, the part before the WS2812B, asks for
0.6 us low after a 1, 150 ns either way: the program is 50 ns short inside a
byte. A V5 part also latches only after a low of more than 280 us. The
brief's 50 us is the first datasheet's, so a host leaves more than 280 us
between frames for a V5 part. These are the model's pulse widths, with ideal
edges, set against the three documents. No LED was on the pin, and the
program stays as it is.

**15, 1-Wire.** `programs/onewire.s` is the master of a 1-Wire bus on pad 13,
written by hand from `docs/onewire-brief.md`: 23 words in one page. The host
sends 0 for a reset, or a count n from 1 to 8 and a data byte for n time
slots. A reset pops one byte with two looks at the wire: 0x80 a device
answered, 0xC0 nobody did, 0x00 the wire is stuck low. Every slot writes a bit
and looks at the wire, and the n looks come back in the top bits of one byte.
The host does the rest: ROM commands, the search, CRC-8 and the change of
speed. The same words serve both speeds of the bus. CLKDIV 220, a tick of 4.4
us, is standard speed, and CLKDIV 32, a tick of 0.64 us, is overdrive; the
host changes between them with RUN = 0, the new CLKDIV, RUN = 1. A slot is
96.8 us inside a command, 10.3 kbit/s, and 14.08 us in overdrive, 71 kbit/s.
A byte takes 805 us and 117 us with the host keeping up, and a reset 1.03 ms
and 0.15 ms. The limits these are held to are the brief's eleven times: the
DS2431's data sheet, a wire that takes up to 3 us to rise (0.5 us in
overdrive) and 50 ns to spare. The rise times are Claude's choice, not
figures from a data sheet. All eleven hold at both speeds. The tightest are in
overdrive, where a read is taken 0.60 us after the chip lets go (0.5 or more)
and 1.88 us after the falling edge (2 or less), and overdrive CLKDIVs 30 to
33 pass the tests while 29 and 34 do not. The simulated device sits at every
corner of four windows from the data sheets. A short session still passes
when one window is stretched: at standard speed with a device that takes a
written bit 11.8 to 70.4 us after the falling edge (the data sheets: 15 to
60), holds a 0 for 13.2 to 88.8 us (15 to 60), starts its presence pulse 6.0
to 62.9 us after the wire is high (15 to 60) and keeps it for 51 to 431 us
(60 to 240), and on a wire that takes 4.3 us to rise; in overdrive with 1.78
to 10.2 us (2 to 6), 1.88 to 11.6 us (2 to 6), 1.56 to 9.0 us (2 to 6), 7.6
to 47 us (8 to 24) and a rise of 0.58 us. Gap D does not show: the program
has no `WAIT` and looks at the wire at fixed moments, so a missing device or
a wire stuck low costs nothing but the byte that says so. Parts that take
their power from the wire and need a strong pull-up are not supported. The
simulated devices are Claude's own; the outside checks are sockit_owm's
1-Wire slave model in Verilog, which is a link layer with one time of its
own, fed by our test, and sigrok's decoders, which hold the wire to a table
of their own. No real part has been on the wire. The tests are
tests/test_onewire.py, tests/test_onewire_device.py,
test/test_onewire_chip.py and test/test_onewire_sockit.py.

*What was awkward.* Finding two CLKDIV values that satisfy both speeds without changing the program. The overdrive read window was the tightest constraint, particularly when accounting for the two-clock input synchronizer and the wire's rise time. Splitting each slot into three stretches and using OUT DIR with inverted data eliminated the need to branch on individual bits. 

*Note, 2026-12-23.* On paper this row read: "Open-drain through the direction
bit, as in the I2C program. A reset is 480 us low, 30 passes of a 16-tick loop
at 1 us ticks. Reset with presence detect, write byte, read byte and a
dispatch on a command byte come to an estimated 26 to 30 words. Not tried."
The verdict was "expected to fit, tight on program memory".

**16, I2C target.** programs/i2c_target.s answers one 7-bit address (0x42; the
header says how to change it) and puts every address byte, then the bytes
written, in the RX FIFO; a read sends bytes from the TX FIFO until the
controller answers NACK. It never drops or invents a byte: it holds SCL low
while the RX FIFO is full and before each byte of a read while the TX FIFO is
empty. Two things made it fit. IN PIN SDA, 2 reads SDA and SCL in one clock,
so a byte's first bit and a START or STOP are told apart by polling, which
works around gap D; that needs SCL to be the pin after SDA. And the second
page holds the address check, the read side and an idle loop that sees a START
at any time, so a CLR in the middle of traffic is always safe. Three limits
are measured, not fixed. In the middle of an address byte, or of a byte written
to the target, a START or STOP is not seen. And a read ends only with the
controller's NACK: after a read left with a START or STOP the target sends its
TX bytes into the next transfer, to any address, and once the TX FIFO is empty
it holds SCL low, which stops the whole bus. And a STOP right after a START,
with no clock pulse between the two, is not seen; UM10204, 3.1.10, note 5,
calls that a void message and an illegal format. Two to eight clock pulses
before the next START then begin an address byte, and the transfer that
follows is missed. After any of these, the target can stay out of step until
the host issues CLR. Its SDA edges come 360 ns or more after SCL falls, its
data is valid 480 ns after, and when it lets SCL go, SDA has been set for at
least 600 ns. The tests are tests/test_i2c_target_program.py,
test/test_i2c_target_chip.py and test/test_i2c_target_outside.py.

*After a STOP, changed 12-28-2026.* The program used to go on to the next byte
there. When SCL pulsed before the next START, it took the pulse for a bit and
read the next address a bit late. UM10204, 3.1.10, note 4, has every START
reset a device's bus logic. SCL pulses there in 6 of 100 recordings of real
buses that were played into the program; no test had thought of it. A STOP now
leads to the idle loop, and no word was added. The way there runs through the
address check with SCL and SDA in ISR, both high. That is a 3, the byte that
reads from address 0x01, so a target set to 0x01 would pull SDA after a STOP
that ends a write to it. UM10204, table 4, reserves that address for CBUS and
lets no I2C device answer it. The other 127 do not do this, and a test holds
both.

*Spikes, measured 2026-12-22.* A fourth limit is the chip's and not the
program's. UM10204 asks a fast-mode device to suppress spikes of up to 50 ns
on SDA and SCL (tSP, Table 10) and asks nothing of a standard-mode device.
The chip has no input filter. In the Python model, on a 400 kHz bus with SCL
low for 1.3 us and high for 1.2 us, one spike was put into a write of two
bytes, at every fifth clock of the transfer in turn: the line inverted for
1 clock (20 ns) or for 2 clocks (40 ns). A 20 ns spike on SCL gave wrong
bytes or a wrong ACK at 523 of 708 positions, and a 40 ns spike at 553 of
708. On SDA a 20 ns spike did so at 0 of 708 positions. A 40 ns spike on SDA
did so at 22 of 694, and at one of them it left the chip holding a line. So
the target does not meet tSP at 400 kHz. A filter is hardware that the frozen
RTL does not have. A 100 kHz bus was not measured with spikes.

**17, MDIO.** programs/mdio_controller.s is the management side of an Ethernet
PHY's control bus. The host sends a byte count, the bytes to drive on MDIO and
the number of bytes to read back; mockingbird/mdio.py builds a clause 22 read
(34 ones of preamble and 14 bits, then 2 bytes read after the turnaround) and
write (32 ones and 32 bits). Gap I shows here: the 14 bits of a read's header
are not whole bytes, so the host sends two more ones before the preamble,
which a PHY takes as the idle line. MDC is at most 1.67 MHz, high at least 240
ns and low at least 360 ns, MDIO moves 480 ns after MDC rises and is set 240
ns before the next rise, and a PHY's bit is read 560 ns after the edge it
answers. The limits these are held to (a 400 ns period, 160 ns high and low,
10 ns set-up and hold, the PHY's output 0 to 300 ns after MDC rises) are
clause 22 as commonly quoted, not read from the standard; a second source
confirmed all but the 160 ns. The PHY in every test is Claude's own mdio.Phy,
so sigrok's decoder is the only outside check. The tests are
tests/test_mdio_controller.py and test/test_mdio_chip.py. Clause 45 frames
take the same program with other bytes from the host; they were not tested.

**18, UART with a parity bit.** programs/uart_tx_parity.s sends 8E1 frames and
works out the parity bit itself: the host pushes the data byte, as for
uart_tx.s. The chip has no instruction that tests a data bit, and this program
does it with four: MOV ISR, OSR copies what is left of the byte, IN NULL, 7
shifts the copy left by seven so that only the bit that goes out next is left,
and MOV X, ISR and JMP !X branch on it. A JMP takes one tick whether it jumps
or not, so a 0 and a 1 take the same time and every bit of a frame is 8 ticks.
As in row 9's second program the bit loop is there twice and the copy the
engine is in is the parity so far. The cost: six instructions a data bit where
uart_tx.s executes two, 23 words against 8, and X, Y and ISR all in use, so the
same engine cannot receive. For odd parity two SETP levels are swapped; that
was not tested. tests/test_uart_parity.py compares every clock of the line with
the 8E1 frame of each byte, with its own decoder (mockingbird/uartx.py, checked
on frames written out by hand): all 256 bytes back to back at 115200 baud,
where a frame is exactly 4752 clocks, the same at CLKDIV 27 and 108, 22 bytes
each alone that take every way through the two copies, a host slower than the
line, and a CLR in the middle of a frame. On the RTL, test/test_parity_chip.py
sends twelve bytes while row 9's checking receiver runs on another engine: the
line is the model's level for level, and sigrok's uart decoder, set to even
parity, reads the twelve bytes with a parity bit and no error. sigrok reads a
bit once in its middle, so the bit lengths rest on the comparison per clock. No
real UART has been on the line. The receiver with a parity check is row 19.

**19, UART receiver with a parity check.** programs/uart_rx_parity.s, 16 words,
receives 8E1 frames and checks the parity bit and the stop bit in the engine,
the way row 9's second program does: JMP PIN looks at RX one tick after the IN
that stored the bit, and the bit loop is there twice. A frame with the wrong
parity bit or a stop bit of 0 pushes nothing: the program waits for the line to
go high and takes the next falling edge as a start bit. The host is not told.
tests/test_uart_rx_parity.py sends all 256 bytes good, with the wrong parity
bit and with a stop bit of 0, and exactly the good ones are popped. Measured at
CLKDIV 54: a sender whose bit is 418 to 448 clocks is read at every alignment,
where the chip's own bit is 432 clocks, so from 3.2 % fast to 3.7 % slow; at
417 and at 449 bytes are lost. Behind row 18's transmitter on a second engine,
60 bytes come back. One thing the test's sender allows for: after a frame with
a stop bit of 0 it leaves the line high for a bit, because with the next start
bit straight after such a frame no receiver can tell where that frame begins.
On the RTL, test/test_coding_chip.py sends six frames, one with the wrong
parity bit and one with a stop bit of 0: the host pops the other four, and
sigrok's uart decoder, set to even parity, prints "Parity error" and "Frame
error" for the two the chip drops. No real UART has been on the line.

**20, Manchester.** programs/manchester_tx.s, 18 words, and
programs/manchester_rx.s, 17 words, code and decode the line in the engine, in
the convention of IEEE 802.3: a 1 is low, then high. The transmitter needs no
XOR. OUT puts the inverse of the bit on the pin, which is the first half; JMP
PIN reads the pin's own level back through the pad; and the second half is the
other level. So TX has to be a bidirectional pad. Every half bit is 8 ticks
whichever way the JMP goes, across a byte boundary too. A frame is a count and
its bytes, and after it the line is low for 37 ticks. The receiver finds the
middle of every bit by its edge. It reads the level after the edge, which is
the bit, looks at the first half of the next bit to learn which edge comes
next, and waits for that edge in a loop of two JMPs, one on the pin and one
that counts X down. That is a wait with a time limit, which WAIT cannot do (gap
D), and its price is that the edge is seen up to two ticks late. When no edge
comes, the frame is over. tests/test_manchester.py compares every clock of the
transmitter's line with the code of its bytes, built from the definition by its
own coder (mockingbird/manchester.py, checked on lines written out by hand):
all 256 bytes at CLKDIV 5, 625 kbit/s; CLKDIV 2 and 25; and CLKDIV 1, 3.125
Mbit/s, where a byte takes 128 clocks on the line and the host port 196 to push
one, so a frame of at most 15 bytes goes out of a TX FIFO that the host filled
with the engine stopped. At CLKDIV 1 the JMP looks 5 clocks after the OUT. The
line is right when the pad's level is back at its input in the same clock, one
clock later or two clocks later, and wrong at three, which is 60 ns. The
receiver reads all 256 bytes and frames of 1 to 16 bytes at every alignment.
Measured at CLKDIV 5, and pinned from both sides: it follows a sender whose
half bit is 35 to 60 clocks, where its own is 40, and it tells two frames apart
when the line is low for 9 ticks or more between them. Its shortfalls: a frame
has to begin with a 1; bits left over at the end of a frame, fewer than eight,
are dropped; and the host is not told where a frame ended. On two engines with
a wire between them the bytes come back at CLKDIV 1, 2 and 5. On the RTL,
test/test_coding_chip.py sends two frames of seven bytes at CLKDIV 1 from one
engine to the other: the host pops all fourteen, every pad is the model's on
every clock, and sigrok's ook decoder, set to Manchester, reads the 55 bits
after the first of the first frame; it knows no frames and the test reads no
further. This is the line code alone, with no preamble, no start of frame and
no CRC. For 10 Mbit/s two engines have to share the line (row 13).

**21, DMX512.** programs/uart_tx_frames.s, 25 words, is a UART transmitter for
buses that send frames: 8 data bits, no parity, two stop bits, a break of any
length, and a second pin that turns a bus driver on and off. The host pushes a
count and that many bytes, which go out back to back, or a 0 and one more byte:
a length L sends a break of L + 1 bit times and a tick, then 3.5 bit times of
high line; a 0 lets the driver-enable pin go low. A bit is 8 ticks, so CLKDIV
25 is the 250 kbaud of DMX512 exactly. A frame with all 512 slots is a break of
100.5 us, where ANSI E1.11 asks a transmitter for 92 or more, a mark of 14 us,
where it asks for 12 or more, and the start code and the slots at 44 us each; a
count holds at most 255 bytes, and the two slots where a new count is taken
come 5.5 us later. That is 22.7 ms a frame, 44 frames a second.
tests/test_uart_tx_frames.py holds the line to the bytes and to the break on
every clock, at CLKDIV 25, 3 and 1 and for breaks of 2 to 256 bit times, and
reads a whole frame from a paced host with its own UART reader
(mockingbird/framed.py). sigrok's dmx512 decoder reads a frame of 24 slots and
marks nothing as invalid. For that test the host pushes every slot with a count
of its own, which puts 5.5 us of mark between slots: with exactly two stop bits
that decoder takes its last sample of a slot on the edge of the next start bit
and loses its place. On the RTL, test/test_uart_tx_frames_chip.py sends a
DMX512 frame with one slot and a LIN frame at CLKDIV 25: every pad is the
model's on every clock, and sigrok's dmx512 and lin decoders read the two
frames. The shortfalls: this is the sending side only, since programs/uart_rx.s
takes bytes but does not see a break; no RS-485 transceiver or fixture has been
on the pins; and RDM, which turns the line around, was not tried.

**22, Modbus RTU on RS-485.** The same program at CLKDIV 54, 115200 baud, or
651, 9600 baud. The host pushes the frame's length, its bytes with the CRC, and
the command that turns the driver off. The driver-enable pin goes high one bit
time before the first start bit and low 6 ticks after the last stop bit, so the
device's answer finds the bus free; both are held on every clock by a test. The
bytes are 8N2, the format the Modbus standard gives for a line without parity;
its default is even parity, which this program does not make (row 18 does, one
byte at a time, with no driver-enable pin). The CRC is the host's: the engine
has no XOR. mockingbird/framed.py has it, held to the catalogue value 0x4B37
and to a request written out by hand. sigrok's modbus decoder, on top of its
uart decoder, reads the request's device, function, address and count and
prints "CRC correct", and does not for a frame with a wrong CRC. The
shortfalls: a Modbus receiver ends a frame when the line is quiet for 1.5 byte
times, and this program waits for the host with the line quiet, so the host has
to keep ahead; the port does from CLKDIV 3 up, by a test, and a late host
leaves a gap, by another. Nothing reads the answer: uart_rx.s on a second
engine could take its bytes, which was not tried. The silence of 3.5 byte times
between frames is the host's to keep. No chip-level test runs at these rates;
the words are those of row 21.

**23, LIN master frames.** The same program at CLKDIV 326, 19172 baud where
LIN's fastest rate is 19200. A frame is a break of 13 bit times, here with a
tick more, a delimiter, here 3.5 bit times, the sync byte 0x55, the protected
identifier, up to 8 data bytes and a checksum. The header takes 38.6 bit times
with the bytes in the FIFO, where LIN allows 47.6. The identifier's two parity
bits and the checksum are the host's; mockingbird/framed.py has both, held to
the example of the LIN specification. sigrok's lin decoder reads the frame,
checks the parity bits, computes the checksum itself, and names a checksum with
one bit turned over as invalid. The shortfalls: the master sends the whole
frame here. For a frame that a slave answers, the master sends the header and
uart_rx.s on a second engine could take the answer; that was not tried. Nothing
checks that the line carries what was sent, which a LIN node does. No LIN
transceiver or node has been on the pin. The chip-level test of row 21 sends
its LIN frame at 250 kbaud, to stay short; the model tests run LIN's own rate.

**24, MIDI.** No new program. MIDI is 8N1 at 31250 baud, and programs/uart_tx.s
and programs/uart_rx.s count 8 ticks a bit, so CLKDIV 200 is that rate exactly.
tests/test_midi.py reads twenty bytes off the transmitter's line; sigrok's midi
decoder, on top of its uart decoder, names the six messages in them, a pitch
bend and a system exclusive message among them; and the receiver takes a stream
as a keyboard sends it, with status bytes left out and a timing byte in the
middle of a message, from senders 1 % slow and fast, which is what MIDI allows.
The messages are the host's to make and to read. MIDI on a cable is a current
loop with an opto-isolator at every input; none of that is here, and no
instrument has been on the pins. Model only.

**25, I2S.** programs/i2s_tx.s, 32 words, sends 16-bit stereo sound in the
Philips format to a DAC or an amplifier that takes its clocks from the chip.
Three pins: SCK, the bit clock; WS, low for the left word and high for the
right; SD, the data, top bit first. The host pushes four bytes for every pair
of samples. A bit is 16 ticks, SCK low for 8 and high for 8, whichever way the
program goes; the PULL of the next byte and the reload of the bit count sit in
the high half of a byte's last bit. WS has to change one bit before a word's
first bit, so the low byte's loop ends one bit early and the last bit is
written out twice, once for each level of WS, with Y remembering which word it
is. With CLKDIV 2 a bit is 32 clocks: 48.83 kHz, 1.7 % above 48 kHz, which a
DAC follows: the sound is 1.7 % fast, a third of a semitone high. A byte then
lasts 256 clocks and the host port pushes one in 196, so the host keeps ahead;
when it does not, SCK stops high until the byte comes. 44.1 kHz is not reached:
16 ticks a bit give 48.83 or 39.06 kHz. tests/test_i2s.py holds the three lines
on every clock to lines built from the format's definition
(mockingbird/i2s.py), at CLKDIV 1, 2 and 6, and its reader takes the words
back. Measured against the I2S specification's times for a transmitter: SD and
WS change 9 or 10 ticks after a rising edge of SCK, which holds them past it
and has them settled at 0.625 of a period, where 0.8 is the limit. At the start
the program sends one bit with WS high and one in which WS goes low, whatever
an earlier program left on the pins, so the first word is framed like every
other. sigrok's i2s decoder reads the words and warns of none. On the RTL,
test/test_i2s_chip.py sends four pairs of samples: every pad is the model's on
every clock, and sigrok reads the words again. The shortfalls: 16 bits only; no
master clock, which some DACs need; no receiver; and no DAC has been on the
pins.

**26, NEC infrared.** programs/ir_nec_tx.s, 31 words, drives an infrared LED,
through a transistor, with the frames of the NEC remote control protocol. The
program makes the carrier itself: a loop of three instructions is one cycle of
6 ticks with the LED on for 2, and CLKDIV 219 makes that 38.05 kHz. A frame is
a leader of 342 cycles, 9 ms, a pause, 32 bits and a last burst; a bit is a
burst of 21 cycles and a pause, and its value is the time to the next burst,
257 ticks, 1.126 ms, for a 0 and 514 ticks, 2.251 ms, for a 1. The host pushes
the pause after the leader, the number of bits and the bytes: 127 and 32 and
four bytes for a frame, 63 and 0 for a repeat code, which is the leader, half
the pause and one burst. X counts cycles and ticks, Y the bits of a byte, and
ISR the bits still to send, so the bit test of row 18, which needs X and ISR,
has no room. The bit goes out on a second pad instead, and JMP PIN reads it
back 4 ticks later: two words, no register, and a pad that nothing else may
use. tests/test_ir_nec.py counts bursts and pauses in ticks at CLKDIV 4, where
a frame is 60,000 clocks; every time of the program is a number of ticks, so
they are the times of CLKDIV 219 too. Against the protocol's times all are
within 2 %. The first bit of every byte is 2 ticks, 9 us, longer than the
others, for the PULL and the reload of Y (gap J). The reader of
mockingbird/nec.py, itself held to a frame built from the protocol's times,
reads frames with 8-bit and 16-bit addresses and repeat codes from a paced
host. At CLKDIV 219 itself, 4.3 million clocks, sigrok's ir_nec decoder names
the leader, the four bytes, the stop bit and the repeat code; it checks each
byte against its inverse and accepts 5 % on every time. On the RTL,
test/test_ir_nec_chip.py runs the program on two engines at once, a frame on
one and a repeat code on the other, at CLKDIV 2: at the protocol's rate the
frame alone would be two and a half hours at gate level. Every pad is the
model's on every clock. The shortfalls: the program does not keep two frames
apart, so the host pushes the next one when it is due; a late byte leaves the
LED off and stretches a pause, which a receiver drops; other infrared protocols
were not tried; nothing receives; and no LED or receiver module has been on the
pins.

**27, AM2302 (DHT22).** programs/dht22.s, 19 words, reads Aosong's humidity and
temperature sensor on its one open-drain wire. The host pushes any byte. The
pad pulls the wire low for 258 ticks, 1.29 ms at the program's CLKDIV 250, and
lets go; the sensor answers with a low and a high of 80 us and then sends 40
bits, each a low of 50 us and a high of 26 us for a 0 or 70 us for a 1. The
program waits for each high with WAIT and looks at the wire again 9 ticks, 45
to 50 us, later: IN takes that level as the bit. Five bytes go to the host: the
humidity and the temperature, each 16 bits in tenths, and a checksum, their
sum, which the host checks, since the engine cannot add. tests/test_dht22.py
has a sensor (mockingbird/dht.py) written from the data sheet with every time a
parameter. Readings are right at both ends of the data sheet's ranges at once.
Measured, with the other times typical, and pinned from both sides: the high of
a 0 may be 16 to 44 us, where the data sheet has 22 to 30; the high of a 1 has
to be 50 us or more, where it has 68 to 75; the low before a bit has to be 40
us or more, where it has 48 to 55. The narrow side is a byte boundary, where
the PUSH, a jump and the reload of X bring the program back to the wire 3 ticks
later than inside a byte. sigrok's am230x decoder has a table of its own for
these times, wider than the data sheet's, and both of its ends are read too. A
wire that takes 20 us to rise after the start is read as the sensor's answer,
and the reading is wrong; 15 us is right. The PUSH does not wait: a host that
has left 16 bytes in the FIFO loses the next ones and finds RX_OVF set, and the
program stays in step with the sensor. A waiting PUSH was tried first and left
the program parked in the middle of a reading. sigrok's am230x decoder reads
the wire, start and answer included, and checks the checksum itself. On the
RTL, test/test_sensors_chip.py runs the program at CLKDIV 10 with a sensor 25
times as fast, since a reading at its own rate would be about 13 minutes at
gate level; every pad is the model's on every clock, and the same decoder reads
the wire with the times scaled back. The shortfalls: WAIT has no time limit, so
with no sensor the program stays where it is until the host clears the engine
(gap D); the two seconds between readings are the host's; the DHT11, which
wants a start of 18 ms, was not tried; and no sensor has been on the pins.

**28, pulse width.** programs/pulse_width.s, 17 words, sends a trigger pulse of
16 ticks on one pin and measures the pulse that comes back on another, which is
how an HC-SR04 ultrasonic ranger reports a distance: its echo pin is high for
the time the sound took, 58 us for each centimetre. The host pushes any byte
and pops two, a 16-bit count. The count is of looks at the pin: a loop of JMP
PIN and JMP X-- is a look every 2 ticks, and after 256 looks X is set again and
Y counts down, which costs 2 ticks more. X and Y start at 255 and the program
pushes their inverses, so the host gets the number of looks, n, and the width
is 2 n + 2 (n / 256) + 2 ticks (mockingbird/pulse.py).
tests/test_pulse_width.py measures 331 widths with a tick of 2 clocks: every
one is read to within 1 tick below and 2 above. At CLKDIV 50 a tick is 1 us:
pulses of 5.8 and 23.2 ms read as 100 and 400 cm to within a millimetre. The
longest pulse that reads right is 131,583 ticks; a longer one ends the count
and reads as ff 00, which is also the count of a pulse of 131,072 ticks, so
that one count tells the host nothing. An HC-SR04's range of 2 to 400 cm is a
pulse of 116 us to 23.2 ms. How long its echo is with nothing in range is in
none of the data sheets that Claude read; 38 ms, which stood here before, was
found only as a limit in the example program of one seller's guide. The sheets
want 60 ms or more from one trigger to the next. The program does not keep that
time, the host has to. The PUSH waits, so a host that pops late loses nothing.
On the RTL, test/test_sensors_chip.py runs it on a second engine beside the
reader of row 27, three pulses at CLKDIV 2: every pad is the model's on every
clock. No outside decoder was found for this, so the check is the count against
the pulse that the test itself made. The shortfalls: WAIT has no time limit, so
with no pulse the program stays where it is until the host clears the engine
(gap D); a pulse that is already high when the program gets to it is measured
from there; one pulse a trigger; and no ranger has been on the pins. An HC-SR04
runs on 5 V, so its echo needs a divider before a 3.3 V pin.

**29, SPI devices.** No new program. programs/spi_master.s holds CS low around
the bytes of one count, and that is what four common devices need. A MAX7219
LED display driver takes 16 bits, a register number and a value, and loads them
when CS rises. A 74HC595 shift register shifts on SCK and copies the bits to
its eight outputs on the rising edge of its latch clock, which CS is; two in a
chain take two bytes, and the first byte ends in the second chip. A WS2801 LED
string takes three bytes for every LED and an APA102 string a start frame, four
bytes for every LED and an end frame; neither uses CS.
tests/test_spi_devices.py runs all four at CLKDIV 3, 2.78 MHz. Thirteen MAX7219
writes are held to the data sheet's times, which the program meets with 60 ns
where 25 are asked for the data and 180 ns where 50 are asked for the clock,
and sigrok's max7219 decoder names every register written. The 74HC595 is a few
lines in the test: a shift register and a latch. sigrok's rgb_led_spi decoder
names six WS2801 colours; the APA102 frame is compared byte for byte. One thing
is awkward: the program pushes a received byte for every byte sent, and these
devices send none, so the host has to pop bytes it does not want; if it does
not, the clock stops after the seventeenth byte until it does. The shortfalls:
model only; the devices are sigrok's decoders and a few lines here, not models
from their makers; a MAX7219 and an APA102 run on 5 V and want a level shifter
after a 3.3 V pin; and none of the four has been on the pins.

**30, PWM.** programs/pwm.s, 13 words, holds one pin high for a part of every
period: the brightness of an LED or the speed of a motor behind a driver. The
host pushes a level, 0 to 255, and the level stays until the next byte. A
period is two counting loops, X for the high part and Y, loaded with the
level's inverse, for the low part, so it is 267 ticks whatever the level, and
the pin is high for the level plus 3 of them: 1.5 % at level 1 and 96.3 % at
level 254, in steps of 0.37 %. Level 0 jumps over the high part and level 255
over the low part, so the two ends are a steady low and a steady high with no
sliver of the other. PULL NOBLOCK is what keeps the level: on an empty FIFO it
loads OSR from X, and since X is counted down in every period, ISR holds the
level and hands it back to X just before the PULL. A new level is taken only
there, at the start of a period, so no pulse is cut or stretched by a change.
tests/test_pwm.py counts the high and low ticks of all 256 levels, changes
levels at odd times and checks that every rising edge is 267 ticks after the
last, and gives the program six bytes at once: each is used for one period. At
CLKDIV 9 the period is 48.06 us, 20.8 kHz, above what a motor makes audible;
sigrok's pwm decoder measures the duty cycle of three levels to six places and
that period. On the RTL, test/test_motion_chip.py runs it beside rows 31 and
32, three engines at once: every pad is the model's on every clock. The
shortfalls: 8 bits; one pin, so a motor bridge with two inputs and dead time is
not this; the frequency is CLKDIV's to set, in steps; and no LED or driver has
been on the pin.

**31, servo.** programs/servo.s, 18 words, makes the pulses that a hobby servo
or a model speed controller reads as a position: one pulse about every 20 ms, 1
ms long at one end of the travel and 2 ms at the other. The host pushes a
position, 0 to 255. With CLKDIV 200 a tick is 4 us and the pulse is 500 us and
8 us more for every step of the position: 0.5 ms at 0, 1.5 ms at 125, 2.54 ms
at 255, which also covers servos with a wider range. The low time is a fixed
4621 ticks, 18.48 ms, so the period goes from 19 to 21 ms with the position and
is 19.98 ms, 50.04 Hz, in the middle. The position is kept as in row 30. Before
the first byte there is no pulse, so a servo is not driven to an end at power-
up. tests/test_servo.py counts pulses and low times in ticks for thirteen
positions, changes the position in the middle of a pulse, and runs position 125
once at CLKDIV 200, where sigrok's pwm decoder measures 1.5 ms of 19.984. The
first version skipped the first position when two bytes were waiting at the
start; a test showed it and the start now jumps past the second PULL. On the
RTL, test/test_motion_chip.py makes the pulses for two positions with a tick of
one clock. The shortfalls: one servo to an engine; the period is not exactly 20
ms, which a servo does not need but a strict receiver might; and no servo has
been on the pin.

**32, stepper.** programs/stepper.s, 15 words, makes STEP and DIR for a stepper
motor driver such as an A4988 or a DRV8825. The host pushes two bytes for a
run: the direction in bit 7 with the number of steps, up to 127, below it, and
a speed byte s. OUT puts bit 7 on DIR, and what is left in OSR is twice the
number of steps, which X counts down, one for every edge of STEP. STEP is high
for s + 5 ticks and low for s + 5, each a loop of Y. With CLKDIV 50, a tick of
1 us, that is 100,000 steps a second at s = 0 and 1923 at s = 255. A motor
cannot start at full speed, so a move is a row of short runs with s going down
and up again, a ramp in steps; with the next run in the FIFO the low time
between two runs is 6 ticks longer than inside one. tests/test_stepper.py makes
every number of steps both ways and counts them, measures the high and low
times for five speeds, checks that DIR moves 4 ticks before the first step of
its run and not again, and runs a ramp of seven runs. At CLKDIV 50 the times
are 5 us high, 5 us low and 4 us from DIR to STEP, where an A4988 asks for 1
us, 1 us and 200 ns and a DRV8825 for 1.9 us, 1.9 us and 650 ns. sigrok's
stepper_motor decoder measures 20,000 and 10,000 steps a second and counts the
position up and down again. On the RTL, test/test_motion_chip.py runs a ramp of
44 steps, 28 forward and 16 back, and the same decoder counts them. The
shortfalls: the host counts the position and makes the ramp; an empty FIFO
stops the motor at once, which at speed loses steps; the driver's enable and
microstep pins are the host's; and no driver or motor has been on the pins.

**33, Wiegand.** A card reader or a keypad sends its bits to a door controller
on two lines that idle high: a short pulse low on D0 is a 0 and on D1 a 1, and
a frame is a row of pulses and then silence. The common frame has 26 bits, two
of them parity. programs/wiegand_tx.s, 25 words, is the reader's side. The host
pushes the number of bits and the bytes. OUT puts the bit on D0, which begins
the pulse of a 0; JMP PIN reads D0's own level back through the pad, and a 1
gets its pulse on D1 instead, so no register is spent on the bit test (gap B).
With CLKDIV 1250 a pulse is 75 us and a bit 2 ms; the pulse of a 1 begins 75 us
later in its bit than that of a 0. After the last bit both lines are high for
52 ms before the next frame. programs/wiegand_rx.s, 9 words, is the
controller's side. WAIT watches one pin and a pulse can come on either, so the
program reads both pins in one IN behind six 1s, inverts, and jumps back while
the result is 0: a look every 4 ticks, 8 us at its CLKDIV 100. What it then has
in X is 1 for D0 low, 2 for D1 low and 3 for both, and that byte goes to the
host as it is: 26 bytes for a card. The host puts the bits together, takes the
frame as over when no byte has come for a while, and checks the parity. Packing
eight bits to a byte in the program was left out: a frame of 26 bits ends in
the middle of a byte, and only a time limit could tell the program so, for
which no register is left. tests/test_wiegand_tx.py reads the transmitter's
pulses back and counts them in ticks for a card and nine other lengths, also
ones that end on a byte boundary; sigrok's wiegand decoder reads the card at
CLKDIV 1250. tests/test_wiegand_rx.py sends pulses of 20 to 100 us, 200 us to 2
ms apart, which is what readers send. Measured and pinned from both sides: a
pulse of 8 us is seen wherever it falls and one a clock shorter is not always;
between two pulses the lines have to be high for 4 us. Both lines low is one
byte, a 3; a line stuck low is one byte, not a stream. The PUSH does not wait,
so a host that does not pop finds 16 bytes and RX_OVF. One test takes the
transmitter's two pads into the receiver's two pins. On the RTL,
test/test_wiegand_dali_chip.py does the same with two engines and sixteen bits;
every pad is the model's on every clock. The shortfalls: the receiver has no
filter, so a spike that a look falls on is a bit; a byte for every bit is 26
pops for a card; the lines of a real reader are 5 V and want a divider or a
level shifter; and no reader or controller has been on the pins.

**34, DALI.** programs/dali_tx.s, 23 words, sends the forward frames with which
a DALI controller sets light levels and gives commands. The bus idles high. A
frame is a start bit, an address byte and a command byte, top bit first, each
bit two halves of 416.67 us with an edge between them, low then high for a 1;
then the bus has to idle before the next frame. The coding is that of row 20:
OUT puts the inverse of the bit on the pad and JMP PIN reads the pad back for
the second half. What is new is the start bit before the first byte, a count of
two bytes in place of the host's, and the idle time. With CLKDIV 2604 a half
bit of 8 ticks is 416.64 us. The idle time is 264 ticks, 13.75 ms. The first
edition of the standard asks for two stop bits and 9.17 ms between forward
frames; the second, DALI-2, for 13.5 to 14.7 ms from a frame's last rising edge
to the next start bit, which is 13.75 or 14.17 ms here, by the last bit.
tests/test_dali.py holds ten frames on every clock to lines built from the
definition (mockingbird/dali.py), runs one at CLKDIV 2604, and checks that a
command sent twice, as configuration commands must be, is repeated in 42 ms
where the standard allows 100. sigrok's dali decoder names six frames: a level
for short address 5, a broadcast off, a group command, a query and two special
commands. On the RTL, test/test_wiegand_dali_chip.py sends two frames on a
third engine beside row 33's two; every pad is the model's on every clock, and
the same decoder names the frames. The shortfalls: a control gear answers a
query with a backward frame of one byte, 2.9 to 9.2 ms after the forward frame
in the first edition and 5.5 to 10.5 ms in the second, and nothing here reads
it, so this side can command and cannot ask (row 51 can); the second byte has
to be in the FIFO in time; the bus is 16 V and current-limited, behind an
interface circuit, and one that inverts wants the levels the other way round;
the standard itself was not read: its times are those that Silicon Labs' AN1220
gives for the first edition and Beckhoff's documentation of the EL6821 for the
second; and no control gear has been on the line.

**35, NEC receiver.** programs/ir_nec_rx.s, 32 words, is the receiving side of
row 26. An infrared receiver module takes the 38 kHz carrier off, and its
output is low for as long as a burst lasts. A bit is told by when the next
burst comes: 1.125 ms after the last for a 0, 2.25 ms for a 1. The program
takes its time from an edge at every bit, so a remote control's own clock may
be off: after a 0 it is inside the next burst, waits for its end and looks at
the line 0.8 ms later; after a 1 it waits for the next burst and looks 1.3 ms
into it. Low is the next burst again, a 0. With CLKDIV 1758 a tick is 35.16 us.
The host pops four bytes at a time and gets one of three things. A frame is its
four bytes; the host checks that the last two are inverses. A repeat code,
which a remote control sends while a key is held, is 0, 0, 0 and a byte from 1
to 47, what was left of the program's count of the pause after the leader. A
frame that breaks off is its whole bytes, the bits of the byte it broke off in,
and 0 for the rest: the program sees it when the next burst is still low 0.9 ms
in, a leader, fills the group and takes that leader. The three cannot be taken
for one another: a broken frame's last two bytes are inverses only if it is the
frame that was sent, and mockingbird/nec.py sorts them. The PUSH waits for the
host, so a full FIFO costs frames and never the count of four.
tests/test_ir_nec_rx.py builds the module's output from the protocol's times.
Measured and pinned from both sides: remote controls from 16 % fast to 19 %
slow are read with a module that leaves the bursts as they are, and at the
protocol's speed a module may cut 240 us off every burst or add 340; a first
burst of 2015 us is a leader and one of 1945 us is not. One test turns the
bursts of row 26's transmitter into a module's output and reads them; sigrok's
ir_nec decoder reads the same line as the program. On the RTL,
test/test_ir_nec_rx_chip.py runs the transmitter on one engine and this program
on another, with the bench as the module; every pad is the model's on every
clock. The shortfalls: WAIT has no time limit (gap D), so the rest of a broken
frame is only pushed when the next burst comes, and the bit of its last burst
is read as a 1; the program has no filter, so 2 ms of anything is a leader; it
knows no other protocol; and no receiver module has been on the pin.

**36, quadrature.** An incremental encoder, on a motor or behind a knob, has
two outputs, square waves a quarter of a period apart; which one changes first
is the direction. programs/quadrature.s, 22 words, counts the edges of A, two
for a period: up when A rises with B low or falls with B high, down the other
way. B is the JMP pin, looked at one tick after the edge of A is seen. The
engine can only count down, with JMP X--, so a step up is the inverse, a step
down and the inverse again, and each end of the byte has a word that carries on
at the other. The position goes to the host as a byte after every edge. It is a
position and not a step, so that a host which fell behind is right again with
the next byte it gets: the PUSH does not wait, a full FIFO drops bytes with
RX_OVF set, and the count goes on. The program waits for A high and A low in
turn, whatever A does between its looks, so the position is even whenever A is
low. Two of the four carries can therefore never happen, and the program has no
words for them; a test holds the reason. A contact that bounces on A counts up
and down and ends right. tests/test_quadrature.py holds every pushed byte to the
count of A's edges on walks that turn round at every place of a period, with the
FIFO emptied on every clock, which no host can do. Measured and pinned from both
sides: with 8 ticks to a quarter of a period, 4 us at CLKDIV 25 and 62,500
periods a second, it follows every walk; with 6 ticks, 83,000 periods a second,
one that turns round at most twice in any six quarters, and with 5 not even
that. An encoder that rocks over one edge of A at 6 ticks brings its edges
faster than the program goes round. B may follow A after 2 ticks. sigrok's
rotary encoder decoder counts the same two lines, four to a period, and its
count halved is every byte. On the RTL the program runs on a third engine beside
row 35's two. The shortfalls: the edges of B are not counted, which would give
four counts for a period; there is no index input and no filter; a host that
wants more than a byte adds up the differences and must not miss 128 edges; and
no encoder has been on the pins.

**37, DMX512 receiver.** programs/dmx512_rx.s, 15 words, is the receiving side
of row 21. Nothing in a DMX512 frame's bytes says where it begins; only the
break does, the line low for 88 us or more, and a byte for the host cannot
carry that. The status byte cannot either: a program that waits for a start bit
is stalled like one that waits for the host (gap K). So the program takes one
frame for every two bytes that the host pushes. It takes the first, waits for a
break and pushes every slot as it comes, the start code first. At the next
break it takes the second, and the status then shows the TX FIFO empty: the
frame is over, and what the host has popped since its two bytes is that frame.
A break is the line low for 40 us without a look that finds it high, with a
look every 2 ticks; the longest low inside a slot is 36 us. A slot is read like
a UART byte, 8 ticks a bit from the edge of its start bit, and a first stop bit
that is low ends the frame: that is the next break, 37.5 us in.
tests/test_dmx512_rx.py builds the line from these times. Measured and pinned
from both sides: transmitters from 5.8 % fast to 3.8 % slow are read, at every
place of their edges between the program's ticks; 40.5 us of low is always a
break and 40 us never; one tick of mark after the break is enough. Frames of 0
to 512 slots are read whole, and slots may lie 300 bit times apart. With breaks
of 88 us a host that looks at the status every 196 clocks and pushes when it
sees the TX FIFO empty gets every frame; a host whose bytes come later gets
every other frame, whole. The PUSH does not wait, because the sender owns the
timing: a host that does not pop loses slots, with RX_OVF set, and the frame's
end is still marked. One test reads what row 21's transmitter sends, and
sigrok's dmx512 decoder reads the same line as the program. On the RTL,
test/test_readers_chip.py runs the transmitter on one engine into this program
on another at CLKDIV 4, with the bench as the RS-485 pair; every pad is the
model's on every clock, and sigrok's decoder reads the receiver's pin. The
shortfalls: two bytes from the host for every frame; the host has to pop while
the frame comes, a slot every 44 us; a slot whose stop bit is low for any other
reason ends the frame; RDM, which turns the line around, was not tried; and no
RS-485 transceiver or fixture has been on the pin.

**38, Microwire.** The 93C46 family of serial EEPROMs has four lines: CS, high
for a frame; SK, the clock; DI and DO. An instruction is a start bit, two bits
of opcode and an address, 10 bits and more and not whole bytes, and the start
bit has to be the first bit clocked. programs/microwire.s, 18 words, is the
shipped spi_master.s with CS the other way round and a count of bits where that
has a count of bytes. The host pushes the number of bits less one and then the
bits; for every eight bits clocked the program pushes a byte of what DO was,
and one more for the bits left over. mockingbird/microwire.py builds the
instructions and takes the answers apart. After a write, a frame of one bit of
0 reads the status: 0 while the part writes, 1 when it is done. A bit is 7
ticks. With CLKDIV 15 SK is 476 kHz, high for 900 ns and low for 1200; DI is
there 300 ns before the rising edge and stays 1800 after it; CS is high 1.8 us
before the first rising edge and low 1.8 us between frames; and DO is read 540
ns after SK rose on the pad. Microchip's tables for the family ask, in their
slowest column, 1.8 V, for 450 ns of each half of the clock and 250 ns of
setup, of hold and of CS, and give the part 400 ns for its bit.
tests/test_microwire.py measures those times and runs the program against a
simulated 93C46 with its write protection and its busy time. Pinned from both
sides: the part's answer may come 27 clocks after SK rose at CLKDIV 15, 17 at
CLKDIV 10 and 7 at CLKDIV 5, and not one later. The program waits for the host
only with SK low, which the part does not mind, also at the last byte of a
frame with a full FIFO. sigrok's microwire decoder finds the start bits and the
status, and its 93xx EEPROM decoder names the instructions, the address and the
data. On the RTL the program allows writing, writes a byte, reads the status
twice and reads the byte back; every pad is the model's on every clock, and the
same two decoders read the chip's four lines. The shortfalls: the wait for a
write, milliseconds, is the host's, with status frames; the instructions that
write and erase the whole part are frames like the others and were not run; a
frame is 256 bits at most; other parts on Microwire were not tried; DO needs a
pull-up, since the part lets it go while CS is low; and no part has been on the
pins.

**39, PDM microphone.** A digital MEMS microphone is a one-bit converter: it
gets a clock of 1 to 3.25 MHz and puts out a 1 or a 0 at every period, and the
share of 1s is the sound pressure. With its select pin at ground it drives its
bit while the clock is low. programs/pdm_rx.s, 11 words, makes the clock, 4
ticks low and 4 high, reads the bit one tick before the clock rises and pushes
eight bits as a byte. With CLKDIV 6 the clock is 1.0417 MHz, with a duty cycle
of 50 % where the MP34DT01-M asks for 40 to 60, and the host gets 130 kB a
second, a byte every 384 clocks where its port takes one in 196. The PUSH does
not wait, since the clock must not stop: a host that falls behind loses whole
bytes, with RX_OVF set. Making samples of the bits, a low-pass filter and a
slower rate, is the host's; mockingbird/pdm.py has one of three running sums
and three differences. tests/test_pdm_rx.py runs the program against a
simulated microphone. A tone of 1 kHz, put through a one-bit modulator, the
program and that filter, comes back within 2 % with everything else 30 dB below
it. Measured and pinned from both sides: the bit has to be on the line 300 ns
after the clock fell on the pad, where the MP34DT01-M takes 18, and may go 320
ns after it, 160 ns before the pad rises; and with CLKDIV 4, 1.5625 MHz, a host
that pops as fast as its port goes still gets every byte, with CLKDIV 3 it does
not. On the RTL the program runs beside rows 37 and 40 and reads 15 bytes;
every pad is the model's on every clock. The shortfalls: an MP34DT01-M's data
is valid only 10 ms after its first clock edge, so the first 1303 bytes are not
sound, nor those after a stopped clock, and the program pushes them like any
other; one microphone, where two can share the line on the two halves of the
clock; the filter is the host's, and so is keeping up, 130 kB a second without
a pause; 1.0417 MHz is not the 1.024 MHz of a 16 kHz sample rate; and no
microphone has been on the pins.

**40, HX711.** The HX711 is the 24-bit converter on most load cells and kitchen
scales. It has no bus: DOUT goes low when a conversion is ready, 10 or 80 times
a second; every rising edge of SCK then puts out the next bit, the top bit
first; and the number of pulses, 25, 26 or 27, sets the input and the gain of
the next conversion. SCK high for 60 us powers the part down. programs/hx711.s,
17 words, waits for DOUT low, takes a new gain from the host if a byte is
there, and reads three bytes of eight bits: SCK high for one tick, low for
three, DOUT read two ticks after the rise. Then it makes the one to three
pulses more. With CLKDIV 25 SCK is high for 0.5 us, where the HX711 takes 0.2
to 50, and the bit is read 0.94 us after the pad rose, where the HX711 needs
0.1. The program waits for the host only at its PUSH, with SCK low, and its
first word puts SCK low: after a CLR the pad may be high. tests/test_hx711.py
runs the program against a simulated HX711 that counts the pulses and measures
them. Both ends of the range come out as the three bytes of a number in two's
complement; a gain byte pushed before the start or while conversions come
counts from the next read; and pinned from both sides, the bit may come 47
clocks after the rise at CLKDIV 25 and 17 at CLKDIV 10, the fastest that keeps
SCK high for 0.2 us. A host that does not pop stops the program with SCK low,
and SCK was never high for more than a tick. On the RTL the program reads four
conversions at CLKDIV 10 with 26 and then 27 pulses, beside rows 37 and 39;
every pad is the model's on every clock. The shortfalls: a host that does not
pop in time gets a conversion that is old; the gain byte has to be 0, 1 or 2,
and the program does not check it; powering the part down on purpose is not
offered; and no HX711 has been on the pins.

**41, gamepads.** An NES or SNES pad is a shift register on three lines. A
pulse on LATCH takes the buttons in and puts the first on DATA, each rising
edge of CLK puts out the next, and a pressed button reads 0: 8 bits for an NES
pad, 16 for an SNES pad, of which the last four read 1. The same three lines
read any chain of 4021 or 74HC165 registers. programs/gamepad.s, 16 words,
takes one byte from the host for a reading, the number of bits less one, makes
the latch pulse, reads and clocks that many bits, and pushes a byte for every
eight and one more for bits left over. With CLKDIV 150 a tick is 3 us: LATCH is
high for 12 us and a bit takes 18, as a console makes them, and a reading of 8
bits takes 174 us. A console reads its pads 60 times a second; here the host
sets the pace. tests/test_gamepad.py runs the program against a simulated pad
whose register loads while LATCH is high and shifts on CLK's rising edge. Every
button comes out in its place, alone and together, for both pads, and chains of
1 to 256 bits are read whole. Measured and pinned from both sides: the register
may take 447 clocks, 8.94 us, from an edge to its bit at CLKDIV 150 and not
448; 27 at CLKDIV 10; 3 at CLKDIV 2. The program waits for the host only with
CLK high and LATCH low, so the register keeps its place: a host that does not
pop loses nothing, in a reading or at its end. sigrok's SPI decoder, set as its
NES gamepad decoder asks, reads CLK and DATA, and that decoder names the
buttons of three readings. On the RTL, test/test_ports_chip.py reads a SNES pad
and then an NES pad at CLKDIV 4, beside rows 42 and 43; every pad is the
model's on every clock. The shortfalls: a 74HC165 loads while its pin is low
and wants an inverter on LATCH; a pad on 5 V wants a divider or a level shifter
on DATA; the SNES mouse, the multitap and the other things that plug into the
port were not tried; and no pad has been on the pins.

**42, infrared remote controls in units.** Row 26 sends NEC frames, whose bits
are pauses of two lengths. Most other remote controls send bursts and pauses
that are whole numbers of one unit: 889 us in Philips's RC-5, 444 us in RC-6,
600 us in Sony's SIRC. programs/ir_pattern_tx.s, 20 words, knows nothing of
bits. The host pushes the number of units less one and then the pattern in
bytes, a 1 for a burst and a 0 for a pause, up to 256 units; mockingbird/irp.py
builds the patterns of the three protocols. Row 26 needed a second pad to
branch on the bit it sends. This program does not branch: the carrier runs on
the pad's level all the time, and the unit's bit goes to the pad's enable with
OUT DIR. So IR has to be a bidirectional pad, and the LED's driver needs a
pull-down at its input. With CLKDIV 234 the carrier is 35.61 kHz, 1.1 % under
RC-5's 36 kHz, with a duty cycle of a third, and a unit is 190 ticks, 889.2 us,
with 31 pulses where RC-5 has 32. tests/test_ir_pattern_tx.py holds the LED on
every clock to a pattern built from those numbers, for 1 to 256 units, and RC-5
frames to the protocol's definition: 14 bits of two units, a 1 a pause and then
a burst. Frames pushed one after the other begin 114.0 ms apart, where a remote
control with a key held down has 113.8. With CLKDIV 236 and 13 in the loop the
same words send RC-6, and with CLKDIV 211 and 21 SIRC; tests run both. sigrok's
ir_rc5 and ir_rc6 decoders, behind a simulated receiver module, name the toggle
bit, the address and the command. On the RTL the program sends one RC-5 frame
at CLKDIV 2, beside rows 41 and 43; every pad is the model's on every clock,
and sigrok's ir_rc5 decoder names the frame from the chip's pad. The
shortfalls: sending only, where row 35 receives NEC and nothing here receives
these; sigrok has no decoder for SIRC, so those frames are held only to the
protocol as Claude wrote it down; where a byte is fetched a unit is 2 ticks, 1
%, longer, and a byte that comes late makes a pause longer; RC-6's carrier is
1.9 % under 36 kHz and SIRC's 1.3 % under 40; and no LED or receiver has been
on the pin.

**43, HDMI CEC.** CEC is the one wire in an HDMI cable over which a TV and its
players switch each other on and off: an open-drain line with a pull-up, 2.4 ms
a bit. A message is a start bit and up to 16 blocks of ten bits: eight of data,
the bit EOM that marks the last block, and the acknowledge bit, which the
initiator sends as a 1 and the follower that the message is for pulls to a 0.
In a message to all it is the other way round: a 0 is a follower that refuses.
programs/cec_tx.s, 31 words, is an initiator. It waits until it has seen the
line high for 18.3 ms, sends the start bit and the blocks, reads the
acknowledge bit of each at 1.05 ms and pushes it. The host pushes two bytes for
a block: a control byte and the data. The control byte says whether the block
is the last and, if not, which acknowledge bit lets the message go on. After
any other the message ends there, as the bus asks, and the program stops, with
the line let go, until the host clears the engine; that also drops the blocks
that were left, and the host has no time limit for it. Claude's first version
sent every block whatever the acknowledge bits were, and sigrok's decoder, like
a real follower, did not take the blocks after one that was not acknowledged;
its second went on to the next message by itself, 17 ms later, which a host on
a serial line could not have kept up with. With CLKDIV 7500 a tick is 150 us:
the start bit is low for 3.6 ms of 4.5, where the bus has 3.7 and 4.5, each
give or take 0.2; a bit is 2.4 ms, low for 0.6 or 1.5; and the acknowledge bit,
in which the next block's two bytes are fetched, is 2.55 ms, where a bit may be
2.4 give or take 0.35. tests/test_cec_tx.py runs the program on a simulated bus
whose follower holds every time to those limits. Messages of 1 to 16 blocks
reach one follower and all; a message that nobody takes ends after its header,
and one to all that is refused ends at the block that was refused. Measured and
pinned from both sides: a follower that holds the line for 1.03 ms is seen and
one that holds it for 1.02 is not, where the bus asks 1.5 ms of it; and the
start bit comes after the line was high for 18.5 ms and not after 18.45.
sigrok's cec decoder names three messages. On the RTL the program runs at
CLKDIV 3 with its pad moved to pad 9, beside rows 41 and 42: a message that is
acknowledged and one that is not, after which it has stopped with the rest in
its FIFO; every pad is the model's on every clock, and sigrok's decoder reads
the line. The shortfalls: nothing on the chip is a follower, so it has no
address of its own and cannot acknowledge what is sent to it; the program does
not listen while it sends, so an initiator that begins in the same instant is
not seen and shows only in the acknowledge bits; sending again after a message
that was not taken is the host's; and no TV has been on the pin.

**44, Centronics printer port.** The parallel port of printers before USB:
eight data lines, a pulse on STROBE for each byte, and BUSY, high while the
printer cannot take one. programs/centronics.s, 9 words, makes the eight
bidirectional pads outputs, and for every byte waits until BUSY is low, puts
the byte on the lines with one OUT of eight bits, and pulls STROBE low. With
CLKDIV 50 a tick is 1 us: the lines are still for 2 us before STROBE falls,
STROBE is low for 2 us, and the lines stay for 5 us after it rises, where
printers ask for 0.5 us of each and IEEE 1284 for 0.75. A byte takes 9 us, 111
k a second, if the printer is never busy. tests/test_centronics.py runs the
program against a simulated printer that measures those three times at every
strobe and notes every strobe that comes while it is busy. Random bytes with
random busy times arrive in order, more than the FIFO holds; a 1 and a 0 walk
through the eight lines. Measured and pinned from both sides: a printer that
raises BUSY 297 clocks after STROBE fell, 5.94 us, holds the next byte back,
and one that takes 298 does not; IEEE 1284 gives a printer 0.5 us. Below CLKDIV
22 the program is faster than the host port, and every byte is still right down
to CLKDIV 1: it waits with the last byte on the lines. sigrok's parallel
decoder, clocked by STROBE's fall, reads the bytes. On the RTL the program
sends 15 bytes at its own CLKDIV to a printer that is busy after three of them;
every pad is the model's on every clock, and sigrok's decoder reads the chip's
nine lines. The shortfalls: the program takes all eight bidirectional pads, so
no program that needs one runs beside it; ACK, paper out, select and error are
not read; STROBE is low from the chip's reset until the program starts, and a
CLR in a strobe makes it 1 to 3 us long; a printer's 5 V BUSY wants a divider
or a level shifter; the other modes of IEEE 1284 were not tried; and no printer
has been on the pins.

**45, SPI flash and AVR programming.** No new program. programs/spi_master.s
takes a count and that many bytes, holds CS low around them and pushes a byte
for every byte it sent. An instruction of a serial flash memory is one such
frame: the instruction, an address, and data out or in. tests/test_spi_parts.py
runs the controller at CLKDIV 3 against a simulated flash that answers as a
W25Q80DV does. It names itself with EF 40 14. A page of 32 bytes is written
after a write enable, the host asks for the status in frames of two bytes until
the part is done, and the page reads back; a program without write enable
changes nothing; programming only clears bits and a sector erase sets them. A
frame is 256 bytes at most, so a read brings 252 bytes. Measured and pinned
from both sides: the part's bit may come 40 ns after SCK fell at CLKDIV 1 and
240 ns at CLKDIV 3, and not a clock later. An AVR microcontroller is programmed
over the same four lines while its RESET is held low, and taking RESET high
ends the session. So RESET goes to the pin the program calls CS, and a session
is one frame, up to 64 instructions of four bytes. The tests run the controller
at CLKDIV 40 against a simulated part that answers as an ATmega168 does:
programming enable, whose third byte comes back as 0x53, and the signature 1E
94 06 in one frame; 16 words loaded into a page, the page written, and the
words read back in a later frame; a frame that does not begin with programming
enable reads nothing. An AVR wants 20 ms between RESET falling and the first
instruction: the program takes CS low when it has the count and then waits for
the first byte, so the host pushes the count, waits, and pushes the rest. An
AVR also wants each half of SCK longer than two periods of its own clock, 1 MHz
as it leaves the factory: at CLKDIV 40 the halves are 2.4 us, and a test holds
them to that. sigrok's spiflash and avr_isp decoders, on top of its spi
decoder, name the instructions of both parts with their addresses and data, and
the AVR by its signature. The shortfalls: model only, on a program whose chip
tests are those of row 3; the two parts are simulated from their instruction
sets as Claude knows them; the flash's busy time and the AVR's write times are
the host's to wait; reads faster than 0x03, the dual and quad modes, and an
AVR's fuses and EEPROM were not tried; and neither part has been on the pins.

**46, I2S microphone.** Row 25 sends I2S. This reads it, from a microphone with
a digital output such as the INMP441: the chip makes the bit clock SCK and the
word select WS, and the microphone answers on SD with 24 bits, the top bit one
period after WS fell, and then lets the line go. programs/i2s_rx.s, 28 words,
makes frames of 64 periods of SCK, 8 ticks each, reads SD one tick after SCK
rose in periods 1 to 24 of the left word, and pushes three bytes a frame, the
top byte first. It starts with the right word, so that the first left word
begins with WS falling whatever the pin was before. With CLKDIV 6, SCK is
1.0417 MHz and a sample comes at 16.28 kHz, 1.7 % above 16 kHz. The program
waits for the host only at its PUSH, with SCK high: a host that falls behind
stops the clock and loses nothing, and the bytes stay three to a sample.
tests/test_i2s_rx.py runs the program against a simulated microphone that takes
WS on SCK's rising edge and puts each bit out after the falling edge. The
largest and smallest samples and random ones arrive whole from the first frame
on. Measured and pinned from both sides: the microphone's bit may come 27
clocks, 540 ns, after the falling edge at CLKDIV 6, 7 clocks at CLKDIV 2 and 2
at CLKDIV 1; and CLKDIV 2, 3.125 MHz and 48.83 kHz, is the fastest clock at
which a host that pops as fast as the port goes never stops SCK. With 16 bytes
in the FIFO the clock stops in the sixth frame, and goes on when the host pops.
A second microphone that sends in the right word does not change the samples.
sigrok's i2s decoder names each left word. On the RTL, test/test_meters_chip.py
reads five samples at CLKDIV 2, beside row 47; nobody pops there, so the
program then holds SCK high with its FIFO full; every pad is the model's on
every clock, and sigrok's decoder names the five words from the chip's pads.
The shortfalls: the left word only, so a microphone whose select pin is high is
not read; three bytes a sample at a fixed 64 periods a frame; a microphone
whose clock stops takes some time to wake, which is from what Claude knows of
such parts and was not read; the sample rates are those the divider gives,
16.28 and 48.83 kHz; and no microphone has been on the pins.

**47, input capture.** Some signals carry their data in the time between edges.
A SENT sensor, the one-wire link of pressure and throttle sensors in cars,
sends each four bits as the time from one falling edge to the next: 12 to 27 of
its ticks of 3 us, after a pulse of 56 that gives the tick. A radio control
receiver sends a channel as a pulse of 1 to 2 ms. A tachometer sends a period.
programs/capture.s, 15 words, has one input. From the first falling edge on it
pushes a byte for every phase of the line, low, high, low: the number of looks,
2 ticks apart, that found the line where it was. A phase of t ticks gives (t -
5) / 2. A phase of 515 ticks or more gives 255, and the program waits for its
end, so the bytes stay in step with the phases. The PUSH does not wait, since
the line does not. mockingbird/capture.py is the host's side: bytes to ticks,
to periods, and to SENT messages, found by their pulse of 56 and checked by
their checksum nibble. tests/test_capture.py feeds the program lines built from
lengths. Phases of 5 to 513 ticks, with the first edge at 13 places of a look,
each read to 2 ticks, and so does a low and a high together. Measured and pinned
from both sides: a row of 300 phases of 95 clocks, 5 ticks, is all seen; six
phases of 86 clocks, 4.5 ticks, in a row are all seen and of seven some are
missed; a pulse of 2 ticks is seen between long phases and between phases of 5
ticks, and not between phases of 4 ticks; one a clock shorter between long
phases is not always seen; a phase of 513 ticks has a count and one of 515 has
not. With CLKDIV 19 a look is 0.76 us. Six SENT messages of six data nibbles,
with the nibbles 0 and 15 next to each other, are read with their checksums
right at a sensor tick of 3 us and at 2.4 and 3.6, the 20 % the standard allows,
at 13 places of a look; so are messages of three nibbles with a pause pulse; a
nibble made one tick longer is called a wrong checksum. The pulse of 56 has to
stay under 255 looks: a tick of 3.82 us is read and 3.84 is not, and a sensor
with 6 us reads the same with CLKDIV 38. With CLKDIV 200 a look is 8 us and the
pulses of a radio control receiver read to 8 us. A host that pops as fast as the
port goes follows a line with a phase every 200 clocks, and not one with a phase
every 180. sigrok's pwm decoder measures 20 periods and duty cycles of a random
line, and they agree with the program's bytes to the 2 ticks. On the RTL the
program runs at CLKDIV 4 with its input moved to input 1, beside row 46, on a
SENT message of three data nibbles; every pad is the model's on every clock, and
the message is read with its checksum right. The shortfalls: sigrok has no
decoder for SENT, so the messages are held only to the protocol as Claude built
it from a Microchip page and Wikipedia; the status nibble's slow messages are
not put together; a tick outside 2.4 to 3.8 us wants another CLKDIV; a host that
loses a byte no longer knows low from high and clears the engine; a phase
shorter than 5 ticks may be missed in a long row of them, and is then counted
with the phase around it (until 2026-12-30 this note said that low and high are
then swapped, and until 2026-12-31 the header of the program said so; the
program does not do that); a sensor on 5 V wants a divider or a level shifter;
and no sensor has been on the pin. What is on a line that nobody has named,
mockingbird/identify.py says from the same bytes; see docs/naming-a-signal.md.

**48, HD44780 character display.** The controller of the common 16 x 2 and 20 x
4 text displays. On its 4-bit interface it has six lines: RS, which tells an
instruction from a character, E, whose fall takes the data, and D4 to D7; a
byte is two writes, the high four bits first. programs/hd44780.s, 11 words,
takes a byte from the host for every write: four data bits, RS, and in the top
three bits a number of long waits. It puts the five lines out with one OUT,
raises E a tick later, lowers it after one more, and waits, so that a write
takes 57 ticks, and 4098 more for each long wait. With CLKDIV 60 a tick is 1.2
us: E is high for 1.2 us, where the data sheet asks 450 ns; a write takes 68.4
us, where an instruction takes the display 37 us, or 53 with the slowest
oscillator it allows; and a long wait is 4.92 ms, for the 1.52 ms of a clear or
a home and the 4.1 ms after the first write of a start. mockingbird/lcd.py is
the host's side: it splits bytes, adds the long waits, and has the 14 bytes
that bring a display into 4-bit mode from any state, as the data sheet's flow
does. tests/test_hd44780.py runs the program against a simulated display that
checks at every write what the data sheet asks of the bus at 2.7 V, and refuses
a write that comes before the last was done. Two lines of text and random text
at random places, with clears and homes, are on the glass as written; all 256
character codes arrive. The same bytes without the long wait after a clear, or
after the first writes of a start, are refused, so the waits are needed and the
display notes it. Measured and pinned from both sides: CLKDIV 33 is the lowest
for a display at the data sheet's 270 kHz, 47 for the slowest oscillator it
allows and 26 for the fastest; below CLKDIV 23 E is too short. A CLR while E is
high leaves the display with half a byte, and a program before this one may
leave the pins anywhere: the 14 bytes of a start bring it back in step each
time. On the RTL the program runs at CLKDIV 2 with the display made 60 times as
fast in every time it asks for: the first writes of a start, two instructions
and two characters; every pad is the model's on every clock, and the display
shows the two characters. The shortfalls: sigrok has no decoder for this bus,
so the display that judges the program is Claude's own, built from the bus
times, the waits and the instruction table as read on a copy of the HD44780U
data sheet and on Wikipedia; R/W is tied low, so the busy flag is not read and
every wait is a fixed time; the 40 ms between power and the first write are the
host's; the 8-bit interface was not tried; whether a display on 5 V takes the
chip's 3.3 V on its inputs was not checked; and no display has been on the
pins.

**49, LIN slave.** Row 23 is the master's side of LIN: the break, the sync byte
and the identifier, and the response too when the master publishes the frame.
Most frames on a LIN bus are answered by a slave: the master sends the header
and the slave that owns the identifier sends the data and the checksum right
after it. programs/lin_slave.s, 30 words, does that for one identifier at a
time. The host pushes the protected identifier, the number of bytes less one,
and the bytes. The program waits for a break, which is the line low for 83
ticks, 10.4 bit times, or more; it reads the sync byte and the identifier,
compares the identifier with the one it holds by JMP X!=Y, and if they are the
same sends the bytes, the first start bit 2 bit times after the identifier's
stop bit began. Then it takes the next identifier from the FIFO. A host on a
serial line could not answer a header in time itself; here the response waits
in the FIFO before the header comes. With CLKDIV 326 the rate is 19172 baud.
tests/test_lin_slave.py runs the program on a simulated bus that is low while
anyone pulls it low, with a master and other slaves. For each of the 64
identifiers the slave answers its own header and not one that differs in one
bit. Responses of 1 to 8 data bytes are whole, with LIN 1's checksum and LIN
2's. Another slave's eight bytes of zeros are not taken for a break. Measured
and pinned from both sides: low for 83 ticks is a break and for 82 it is not; a
master whose bit is 4.6 % shorter or longer than the chip's is answered at
every place of a tick, and one 6.5 % shorter or 6.9 % longer is not. LIN allows
a master 0.5 %. A whole frame of four data bytes takes 85.1 bit times, where
LIN allows 117.6. A pad is low from reset, and a program started while the bus
is still low waits for it to rise; a test holds the bus low for 47 bit times
and the first header after it is answered. sigrok's uart and lin decoders read
the bus: the master's header and the slave's response are one frame to them,
and the checksum, which that decoder computes itself, is right; with a wrong
checksum from the host it says so. On the RTL, test/test_lin_chip.py runs a bus
of three engines at CLKDIV 8: the master of row 23 sends a header that nobody
has and one for the slave, the slave answers the second, and the listener of
row 50 pushes the response; every pad is the model's on every clock, and
sigrok's decoders name the frame from the chip's bus. The shortfalls: the sync
byte is not measured, so the chip's clock has to be as good as a crystal; one
identifier at a time, in the order the host pushed them, so a slave with
several frames has to know the schedule; the program does not read back what it
sends, so it does not see a second slave that answers too; the checksum is the
host's; TX is low from the chip's reset until the program starts, which holds
the bus; sleep and wake-up were not tried; and no transceiver has been on the
pins.

**50, LIN listener.** The other half of a slave, and a master's way to read
what a slave answers: programs/lin_listen.s, 28 words, has one input. The host
pushes the protected identifier of a frame and the number of bytes in its
response less one; a frame's length belongs to its identifier. The program
finds the break as row 49 does, reads the identifier, and if it is the one
asked for pushes the bytes that follow, that many, with a PUSH that does not
wait. Then it takes the next request. Each bit is read 3 to 4 ticks after it
began, as in uart_rx.s. tests/test_lin_listen.py runs it on the bus of row 49.
Only the frames with its identifier are pushed, among frames whose identifier
differs in one bit and frames full of zeros. Eight requests wait in the FIFO
and take eight frames in turn. The response may begin right after the
identifier or 20 bit times later. Measured and pinned from both sides, at
CLKDIV 54: a sender whose bit is 3.7 % shorter to 4.6 % longer than the chip's
is read whole with its bytes back to back, at every place of a tick, and one
7.4 % shorter or 6.9 % longer is not. Claude's first version waited for the
line to be high before each start bit, and lost a first byte of 0x00 from a
sender half a percent fast with no space after the identifier; the test of
sender speeds showed it, and the program now goes to the start bit directly, as
uart_rx.s does. A host that does not pop loses bytes, with RX_OVF set, and the
program goes on. On the RTL the listener runs beside rows 23 and 49 and pushes
the slave's response, data and checksum. The shortfalls: the stop bits are not
checked, and neither is the checksum, which is the host's; a response that
never comes, or is shorter than asked, leaves the program waiting for a start
bit, and it then takes the next break for a byte, so the host has to clear the
engine when a frame does not come in its time; one frame for every request; and
no transceiver has been on the pin.

**51, DALI with answers.** Row 34 sends forward frames and its note says what
is missing: a control gear answers a query with a backward frame, a start bit
and one byte in the same coding, and nothing read it. programs/dali_query.s
does both. It has TX and RX on the two sides of an interface circuit, where RX
is the bus with the chip's own frame on it. The forward frame is row 34's, with
the second half of each bit made from the bus read back. Then the program looks
at RX every 2 ticks, 127 times, from 7 ticks after the last bit. If the bus
stays high the host gets a 0 and the mark 8, and the next frame's start bit
comes 266 ticks, 13.85 ms, after the last bit; DALI-2 asks for 13.5 to 14.7 ms
from the last rising edge. If the bus goes low that is an answer's start bit.
From the rise in its middle the program finds every bit by the edge in its
middle, as row 20's receiver does: it looks at the first half of the next bit
10 ticks after an edge, waits for the edge that has to follow until tick 22,
and takes the level after it as the bit. After eight bits the host gets the
byte and the mark 0; if an edge does not come, the bits so far and the mark 9.
The program fills both pages. A JMP stays in its page, so the look at RX is the
last word of page 0, and a low bus there runs on into page 1, which reads the
answer and runs from its last word into word 0; fifteen words are NOPs that
fill the pages. tests/test_dali_query.py runs it on a simulated bus with a
control gear that reads the forward frames off the bus by itself
(mockingbird/dali.py). Seven forward frames are the definition's line on every
clock. Each of the 256 bytes is read as an answer. The first edition of the
standard has an answer begin 2.92 to 9.17 ms after the forward frame's stop
bits, 88 to 208 ticks after its last bit: every clock of that is read, and so
is anything from 0 to 258 ticks; at 259 the host is told there was no answer. A
receiver has to take half bits of 333 to 500 us; nine bytes are read with half
bits of 75 to 125 % of 416.64 us, 312 to 521 us, at every place of a tick, and
not all of them at 72 and 128 %. The standard's range is for each half bit by
itself: 600 answers in which every half bit has its own length, 81 to 119 %,
are read too. After an answer the program waits until the bus has been high for
32 ticks and then leaves it alone for 242 more, so the next start bit comes at
least 13.6 ms after the answer's stop bits, where the standard asks for 9.17.
Two control gears may begin up to 120 ticks apart, and the host may have its
byte or its mark 9 long before the later one is done: the next start bit still
comes at least 12.9 ms after that one's stop bits. An answer that stops after 0
to 7 bits gives the mark 9 and the bits that came, and so does a bus held low
for 28 ticks inside an answer. Two control gears that answer at once with
different bytes give the mark 9 where their edges fall together, and an answer
or the mark 9 where one is up to a bit and a half behind: never "none", which
is what a search for control gears needs. A host that does not pop loses
answers, with RX_OVF set, and the frames still go out. RX may be 17 clocks at a
tick of 4, 4.25 ticks or 221 us, behind TX; at 18 clocks the frames are wrong.
sigrok's dali decoder names two queries and prints their replies. On the RTL,
test/test_dali_rc5_chip.py runs an answered and an unanswered query; every pad
is the model's on every clock. The shortfalls: the times inside an answer are
not checked beyond its edges, so two answers at once can read as one byte; a
bus that stays low after an answer's start holds the program until the bus
rises; frames of 24 bits, which DALI-2 input devices send, are not here, and
nothing listens for frames of another controller; TX is low from the chip's
reset until the program starts; the second byte has to be in the FIFO in time,
as in row 34; the bus is 16 V through an interface circuit and no control gear
has been on it.

**52, RC-5 receiver.** Row 42 sends RC-5; row 35 reads the NEC code, which is
told by the times between bursts. RC-5 is Manchester code: 14 bits of 1.778 ms,
each a pause and a burst for a 1 or a burst and a pause for a 0, so behind a
receiver module, whose output is low during a burst, every bit has an edge in
its middle. programs/rc5_rx.s, 20 words, is row 20's receiver with the levels
of such a module. The first edge on an idle line is the fall in the middle of
the first start bit. The level after each edge is the inverse of the bit; 11
ticks after an edge the line says which edge comes next, and the program waits
for it until tick 23. After eight bits it pushes a byte; then it puts two 1s
into ISR, under the bits still to come, and when no burst has come 23 ticks
after an edge it pushes the rest. In a whole frame six bits follow the first
eight, and the two 1s are the top of the second byte; in a frame cut short they
stand lower, and a burst of noise gives one byte and no second. So the host can
tell a whole frame (mockingbird/irp.py). tests/test_rc5_rx.py builds the
module's output from RC-5's definition. 256 frames with every command of the
extended protocol and both toggle bits are read. A frame at CLKDIV 5556 has a
half bit of 888.96 us. Measured and pinned from both sides: seven frames are
read with half bits of 81 to 137 % of the program's at every place of a tick,
and not all of them at 78 and 141 %; and with every burst up to 333 us shorter
or longer. A Vishay data sheet, that of the TSOP322, gives a module's output as
up to 5 periods of the carrier shorter than the burst and up to 6 longer, 139
and 167 us; with every burst 167 us shorter or longer the half bits may be 91
to 119 %. Claude's first version looked at the line a tick earlier, 10 ticks
after an edge, and did not read a remote control 9 % slow behind a module that
shortens its bursts; a broken version that the tests let pass led to that
measurement. The second byte comes 3.0 to 3.2 ms after the frame's last edge,
and a frame that follows 2.4 ms after another is read; a remote control leaves
89 ms. A burst of noise, a frame cut short after 1 to 13 bits, a frame with a
burst of 4.4 ms in it and a line that stays low for 22 ms are passed over by
the host's reader, and the frame after each is read. Three frames sent by row
42's program, through a simulated module that needs four periods of the carrier
to see a burst's end, are read. sigrok's ir_rc5 decoder names the toggle bit,
the address and the command of the line that the program read. On the RTL the
receiver reads two frames beside row 51. The shortfalls: the start bits are not
checked by the program, and telling a held key from a new press by the toggle
bit is the host's; a frame of 15 bits can pass as a whole one; RC-6 and Sony's
SIRC are other codes and are not read; no receiver module and no remote control
have been on the pin.

**53, USB Power Delivery.** The two ends of a USB-C cable agree on voltage and
current by packets on the CC line, at 300 kbit/s in biphase mark code: an edge
at the start of every bit and a second one in the middle of a 1.
programs/bmc_tx.s sends such a frame, of any length up to 2048 bits. For each
bit the host sends the line's level in its second half, which turns over at a 0
and stays at a 1; the program makes the first half as the inverse of the half
before, which it reads back from its own pad. A half bit is 12 ticks, 297.6
kbit/s at CLKDIV 7, where 270 to 330 are allowed. After the last bit comes the
edge that ends it, 2.24 us of low, and the line is let go 2.24 or 5.6 us after
the bit; at least 1 us and at most 23 us are asked for. A packet that is
waiting starts 32.5 us later, where 25 are asked for. programs/bmc_rx.s finds
every bit by the edge at its start, takes the level 11 ticks later, which is in
the bit's second half, and waits for the next edge until tick 24. It pushes the
levels, eight to a byte, and at the end of a frame the bits left over with a
mark under them, so the host knows how many there are. mockingbird/bmc.py is
the host's side: levels to bits and back, and for this protocol the preamble,
the start and end symbols, the 4b5b code and the CRC-32. tests/test_bmc_tx.py
holds an Accept message, a source's offer of two voltages and a hard reset on
every clock to lines built from the definition. sigrok's usb_power_delivery
decoder names all three, 5 V at 3 A and 9 V at 3 A among them, and warns when
one symbol is changed. tests/test_bmc_rx.py reads the same packets from lines
that idle low and high. Measured and pinned from both sides: 120 bits are read
at 240 to 340 kbit/s at every place of a tick, and not at 220 and 360; with
every falling edge 500 ns early or late at 300 kbit/s, 200 ns at 330 and 300 ns
at 270, and not all of them with twice that; and two frames need 7.5 us between
them. On the RTL, test/test_bmc_chip.py sends a hard reset from one engine to
another on one pad at full speed; every pad is the model's on every clock. The
shortfalls: this is the line code and not a port. The host has to answer every
message with a GoodCRC packet, and one page read gives 1 ms for that; the
standard's own limit for the start of the answer was not found and may be much
shorter. A GoodCRC is 149 bits, 21 pushes where the FIFO holds 16 bytes, after
the message has been popped and its CRC checked. So taking a port's part
through the SPI host is unlikely without a fast microcontroller, and nobody has
tried. The sender does not look whether the line is free. The levels are 0 to
1.125 V with edges of 300 ns or more, which wants a driver and a comparator
outside the chip. The standard was not read: its numbers are from Texas
Instruments' pages on the TPS25730 and the TUSB422. No USB-C port has been on
the pins.

**54, Qi.** A phone on a charging pad tells the pad how much power it wants by
loading its coil, at 2 kbit/s in the same biphase mark code. So row 53's two
programs serve, the sender with CLKDIV 1042 and the receiver with 1650. A
packet is a preamble of 11 to 25 ones and then bytes with a start bit, odd
parity and a stop bit; the last byte is the XOR of the others; the host makes
and checks all of that (mockingbird/bmc.py). It puts one 0 in front, for which
the sender holds its pad low, so that on a line that idles low the preamble's
first edge is the start of a bit. sigrok's qi decoder names a signal strength
of 128 and a control error of -2 and finds both checksums right.

Until 12-28-2026 the receiver's CLKDIV was 1500, worked out from row 53's, and
the host's reader wanted the start bit of a packet's first byte. In two
recordings of real receivers that found at most 14 of 42 packets; now all 42
are read. One of the two needed the other CLKDIV: its 1 has its second edge
up to 350 us after the first, not 250, and the program looked at the line
after 330 to 390 us. With 1650 it looks after 363 to 429 us, and that receiver
is read whole with 1620 to 1730. The other's second edge comes up to 304 us
after the first; it is read whole with 1490 to 1680 and needed only the
reader. 1650 is the middle of 1620 to 1680, which read every packet of both.
And where a preamble's first edge is the middle of a bit, the receiver is half
a bit late until the start bit, which then goes missing. The reader now does
without it: the header's parity and the checksum are there. It looks for such
a header only where the preamble ends, because ten ones of a long preamble
would otherwise read as a header 0xFF; a packet with that header and no start
bit is not read.
In the model packets are sent and read at Qi's own speed; the test with every
wrong bit and the chip test run at row 53's.

The shortfalls: the transmitter's answers are sent by shifting the power
carrier's frequency, which nothing here makes or reads; when a packet is due
is the host's; the pad has to switch a load on a coil through a circuit of its
own, and the receiver wants one that finds the envelope. The standard was not
read: the coding is as Texas Instruments' page on the BQ51013C and NXP's
AN4701 give it. No coil has been on the pins.

**55, I2C line check.** Not a protocol of its own: a tool for the bench, on a
bus that does not work. programs/i2c_line_check.s lets go of SCL after 5 us of
low and counts the clocks until it is high, with the limit of a WAIT for a wire
that never comes up, and then does the same with SDA. Four looks at both wires
go with each count: at rest, pulled low, let go, and at the end. A wire that
stayed low gets a test pulse before the last look: the chip drives it high for
16 clocks, which I2C itself never does, lets go, and looks 5 us later. High
says that nobody pulls it, low that something pulls it down. Then it calls the
addresses from 119 to 8, and again with SDA as the clock and SCL as the data,
so that a module with its two wires exchanged answers in the second list. On a
right bus a target sees the second list as 504 STARTs and 504 STOPs with two
clock pulses after a START at most, so nobody is addressed; 156 of those STARTs
have a STOP right after them, which the standard calls an illegal format. So
the second list is for a first one that nobody answers.

mockingbird/i2c_line.py has the wires with their faults and turns the bytes
into words. The wires go up as 1 - exp(-t / RC), the formula of UM10204 section
7.1, and the input switches at 0.3, 0.5 or 0.7 of the supply; the count is held
to that formula on the clock, up to 253 clocks, 5.06 us. bus_times() of
tests/test_i2c_rise.py, which is older than the program, measures the calls: at
a rise time of 1000 ns the closest are STOP to START with 4.84 us where 4.7 are
asked for, and SCL high with 4.26 where it is 4.0. The shortfalls: no limit in
the calls, so a wire that stays low hangs them, and the host has to read the
first four bytes before it pushes an address; no second controller on the bus;
the count is a time and not a resistance; the check of SDA makes a START with a
STOP right after it too; a first byte that is odd or below 16 begins a list
without an end; a host that stops the engine in the 0.32 us of the test pulse
leaves the pad driving high; and on the Arty the FPGA's own weak pull-ups hide
a missing resistor but for the count. No wire on a bench has been measured.

**56, DS18B20 check.** Many temperature sensors with that name are copies.
programs/ds18b20_check.s has one on the wire, sends Read ROM, reads the 64 bits
through the CRC register, sends Convert T and asks every 75 us whether the
conversion is over. The study of Chris Petrich (cpetrich/counterfeit_DS18B20 on
GitHub) has 580 to 615 ms for genuine parts at 12 bits and 5 V, six kinds of
copies that are done after 11 to 525 ms, and two that take as long as a genuine
one or longer. So a time under 551 ms says "not genuine" and no time says
"genuine"; that limit is ours, since the data sheet has no shortest time. The
ROM code says it too when it is not 28-xx-xx-xx-xx-00-00-xx.
mockingbird/ds18b20.py turns the 14 bytes into a report that keeps to this. A
genuine part that is set to fewer bits is faster in proportion, and a copy in
one of those bands, as some of those with 226 to 320 ms are, gets no verdict.
Nor does a sensor that says at once that it is done, which a genuine part with
a loose supply wire can do.

tests/test_ds18b20_check.py has two sensors, one strict at the data sheet's
times and one without code in common with it for the long conversions, and two
real ones: the codes, presence pulses and zeros of
tests/recordings/2xds18b20.sr are read from the recording, and the strict
sensor then has them. The recording itself cannot be played into the program,
because its master asks with other commands at other times. Its two codes are
not of the genuine pattern. The bit is looked at 12.96 us after the wire fell
and 7.96 us after the chip let go. The shortfalls: one sensor with its own
supply; no temperature is read, and not the setting of the bits; a copy that
cannot be asked gives no time. The times are the study's, at 5 V; nobody here
has measured a genuine part at the 3.3 V of the Arty, or any sensor, so one
that is known to be genuine has to be timed first.

**57, I2C parts.** No new program. programs/i2c_pump.s takes a START, a STOP or
a few bits to shift as commands, so the host can make any transfer:
tests/test_i2c_parts.py runs it at the CLKDIV of its file, 40, on an open-drain
bus with one simulated part at a time (mockingbird/i2cparts.py). All five parts
set a register pointer in a write and are read after a repeated START. The
LM75's temperature is read at the seven codes that its data sheet lists, from
-55 to 125 degrees; its two limits have their values from power-up, and new ones
and a configuration read back. The DS1307's clock stands still after power-up;
seven bytes in one write set and start it, and it reads right on both sides of
the end of 2026. It shows the time of the START of a read, so a second that
passes in between does not mix two times. The TCA6408A gets its output pattern
before its pins become outputs, so no pin shows another level first. The
MLX90614 speaks SMBus: a read ends with a code over all the bytes of the
transfer, addresses included, which the host checks. The reading that its data
sheet draws, 0x3AD2 with the code 0x30, comes over the bus byte for byte, and
the code is held to four more packets that Melexis works out. A monitor's EDID
is 128 bytes in the layout of VESA's standard, read in one transfer of 15 ms.
SCL runs at 89.3 kHz at most; with the tests' host it is high for 5.6 to 11.2 us
and low for 5.6 to 12.8 us, inside what the DS1307 and SMBus ask for. An address
where no part is shows as a missing acknowledgement and the bus is free again.
sigrok's decoders for four of the parts, on top of its i2c decoder, name the
temperature, the date and time, the expander's registers and the monitor's name
and mode; its decoder for the MLX90614 waits for a write where the part has a
read, so it was not used. The shortfalls: model only, on a program whose own
chip tests are those of row 5; the parts are simulated by Claude from the
makers' pages; a conversion's time and power-up times are the host's; the DS1307
is simulated in its 24-hour mode only; and none of the parts has been on the
pins.

**58, a radio and an Ethernet controller.** No new program. Each instruction of
the two parts is one frame of programs/spi_master.s: a count, the instruction
and its data, with CS low around them. tests/test_net_parts.py runs it at CLKDIV
3, 2.78 MHz, against simulated parts (mockingbird/netparts.py). The nRF24L01+
answers every instruction with its status byte. One host sets a radio to listen
and another sets one to send, with a channel, an address of five bytes and a
payload width; payloads of 1, 7 and 32 bytes go over; the sender's host sees the
flag of an acknowledged payload, the listener's reads the payload in standby. On
another channel the sender gives up and says so, and tries again once the flag
is cleared and CE has been low. The ENC28J60 is an Ethernet port with its own
buffer of 8 KiB. The host reads its revision and, through the MII registers, one
of its PHY; registers of the MAC and the MII come one byte late, which the host
has to know. An ARP request of 42 bytes and frames of 300 and 1514 bytes, the
longest of Ethernet, are written in instructions of up to 256 bytes and sent;
the part pads and adds the CRC. Two frames that come in are found, checked and
given back, and one for another address is left alone. This is not row 13: the
10 Mbit line is the part's work, and the chip talks to the part.

Microchip's errata list faults of the ENC28J60's silicon that its data sheet
does not have, and the tests' host goes around three that touch these transfers:
the receive buffer begins at 0, it is given back up to an odd address only, and
the transmit logic is reset before every frame. A fourth cannot be gone around
here: in revisions B1 and B4 the registers of the MAC are unreliable when SCK is
slower than 8 MHz, so the part has to be a B5 or later, which its revision
register tells. The part also wants CS low for 210 ns after the last clock when
the register is one of the MAC or the MII. The program gives 240 ns at CLKDIV 3
and 160 at CLKDIV 2, so CLKDIV 3 is the fastest for this part, although it takes
20 MHz. sigrok's nrf24l01 and enc28j60 decoders name the instructions, follow
the register banks, and give no warning. The shortfalls: model only, on a
program whose chip tests are those of row 3; the radio's CE pin is not on the
SPI port, so it wants a wire from the host or a second engine, and the tests set
it themselves; the interrupt pins are not used, the host asks for the flags; the
waits are the host's, 1.5 ms after the radio's power-up, 10 us of CE for a
payload, 1 ms after the controller's reset and 10.24 us for a PHY register, and
the simulated parts check only the last; and neither part has been on the pins.

**59, EM4100.** No new program. An EM4100 tag in the field of a reader sends the
same 64 bits over and over: nine ones, ten rows of four bits with a parity bit,
four parity bits for the columns, and a 0, in Manchester code with 64 periods of
125 kHz to a bit. programs/manchester_tx.s sends that with CLKDIV 1600, every
half bit 256 us; a frame holds the tag 32 times without a gap, one second.
mockingbird/rfid.py makes the bits. Which half of a 1 loads the coil the tag's
data sheet shows in a picture, which Claude could not see, and the circuit at
the pin can turn it over as well; so the host can have either, because the same
bytes inverted exchange the two halves of every bit. sigrok's em4100 decoder
reads the number off the line both ways. The shortfalls: between two frames the
line idles for 37 ticks, 1.2 ms, and a reader has to find the header again; a
real tag counts the reader's own 125 kHz where the chip has its own clock, so
the bits drift against the field; reading a tag is not here; model only; and no
coil has been on the pin.

## Gap list

Ranked by how many rows each one blocks or hurts.

| Gap | What the probe saw | Rows |
|---|---|---|
| A. Host throughput and FIFO depth | One byte per 196 clocks, one direction per frame, 4 bytes of buffer | blocks 12; ends a frame of 13 at 108 bytes sent and 150 received, with 16-byte FIFOs; caps 3, 6 and 7 well below what the pins can do; 14 needs 103 kB/s for a whole frame with 39 us of slack |
| B. No instruction tests a data bit | OUT can only put OSR bits on pins or directions, and there is no XOR, so no CRC in the engine. A program can still branch on a data bit: JMP PIN on a bit that is on a pin, one word and one tick (row 9), and four words and four ticks on the bit OSR sends next, with X and ISR taken (row 18). Both rows keep a parity that way, in two copies of the bit loop. Manchester coding is built on a branch of the same kind, on the pad read back (row 20). Bit stuffing is built on both, with a count in Y (rows 11 and 12), and NRZI on the pad read back (row 12). Where X and ISR are both taken, the bit goes out on a spare pad and is read back from it, two words (row 26). In row 33 the pad read back picks which of two lines gets the pulse | 11, 12, 13; the parity of 8 is still the host's |
| C. 32 words, no subroutines | The I2C write alone is 31 words, and so is the I2C pump | 5 fits only with the host running the transaction; 15 was expected to be tight and takes 23 words; 11 and 12 are far over |
| D. WAIT watches one pin and never times out | A missing or misbehaving device parks the engine until the host clears it. A program can wait with a time limit in a loop of two JMPs, one on the pin and one that counts down, and then sees the edge up to two ticks late (row 20's receiver) | 6, 9, 10, 27, 28; a stuck clock stretch in 4 and 5. Row 33's receiver has to watch two pins and looks at them in a loop of four instructions instead. Row 35 pushes the rest of a frame that broke off only when the next burst comes. Not 15, which was listed here on paper: its program has no WAIT |
| E. One engine | UART transmit and receive cannot run together | every row; the page counts concurrency as a plus |
| F. Bit rate is CLKDIV times ticks per bit | A new rate can mean editing the program's delay fields, not just CLKDIV | 2; 13 at 50 MHz; 14 at 60 MHz |
| G. Reaction time of four clocks | 2 synchronizer, 1 tick, 1 output register. Measured in row 6, where it sets the speed: with the three clocks of the 50 ns rule the shortest SCK half period is 7 clocks | 6, 12 |
| H. RX_OVF clears only with a full engine clear | Found while fixing the UART receiver: clearing restarts the program and empties both FIFOs | 1, 2, 9 |
| I. 8-bit data path | Frames that are not a multiple of 8 bits are packed and unpacked by the host | 7, 8, 9 |
| J. Refilling OSR costs three ticks at every byte boundary | The jump, the PULL and the counter reload stretch the last low time of each byte. In row 14 that ruled out any tick above 100 ns and caps the margin at 80 ns. The spec's deferred autopull item names word count as its trigger; here the pressure is timing | 14; in 26 the first bit of every byte is 2 ticks longer |
| K. The status byte does not say where a program waits | A program is stalled at a WAIT as it is at a PULL or a PUSH, so a receiver cannot show the host that a frame is over by stopping. Row 37 takes a byte from the host at the frame's end instead, and the empty TX FIFO is the mark. In row 13 a POP that finds nothing is the mark, because the line is faster than the port, and the receiver then waits for a byte too. The mark comes 2.5 us late for each byte of the frame, and the receiver does not hear meanwhile | 37: two bytes from the host for every frame; 13: one, and 168 us without hearing after a frame of 64 bytes |

What worked in the chip's favour: the delay field made retiming a bit rate a
matter of editing numbers; OUT to a pin group made JTAG's two outputs one
instruction; OUT to a direction bit made open-drain buses natural; pins that
keep their state across a clear leave room for swapping programs mid-task; OUT
to a single pin gave WS2812 its pulse-width coding with no bit test; a JMP that
takes one tick whether it jumps or not made both ways through a bit test the
same length (row 18); a bidirectional pad reads its own level back, which
gave the Manchester transmitter its second half bit and the PS/2 host its
parity bit (rows 20 and 10); JMP PIN on the bus gave the CAN transmitter the
level of its last bit for the stuffing, and its lost arbitration (row 11); an
OUT of two bits moved both USB lines in one clock (row 12); two engines that
take turns on one pin made a line that one alone is too slow for (row 13); and
the status byte shows a finished frame as stalled with an empty TX FIFO.

## Also on the competition page

The page says running protocols concurrently and supporting both controller
and target roles are a plus. Concurrency is gap E. For roles: UART is
symmetric, the SPI target is row 6, and the I2C target is row 16, which
also runs against the I2C controller program on another engine of the chip.

## Limits of this probe

- Model only, except rows 2, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 23, 25, 26, 27, 28, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55 and 56, which also have a chip-level test, and
  rows 4 and 5, which `test/test_i2c_eeprom.py` runs on the RTL against
  Microchip's Verilog model of the 24LC256 where that file is present. The
  Python model matches the RTL clock for clock in the engine unit
  tests, but pads are not modelled. Tiny Tapeout estimates about 10 ns round
  trip through pads and mux, unmeasured.
- The I2C bus has ideal edges, with three exceptions: the timing tests of
  rows 4 and 5 also let SCL jump high late, up to the longest rise time the
  specification allows; `tests/test_i2c_rise.py` lets SCL and SDA rise as an
  RC curve, with the inputs switching at 0.3, 0.5 and 0.7 VDD (notes 4 and
  5); and `tests/test_i2c_late_target.py` lets the target's SDA edges come
  late, by one delay for a whole run. Every falling edge stays ideal, and no
  real bus has been measured. Microchip's EEPROM model has
  ideal edges too, and the run against it checks no timing. The SPI
  loopbacks and the SPI target's bus have no wire delay. The JTAG tests of
  row 7 delay TDO, by whole clocks in the model and by nanoseconds on the
  RTL; the older JTAG loopback in `tests/test_probe.py` has no delay.
- Every 60 MHz figure assumes the chip is clocked at 60 MHz. The design is
  hardened for 50 MHz. A trial run of the same sources closed timing at 60 MHz
  (`docs/decisions.md`, 12-03-2026), and 60 MHz has not been adopted. The sender
  and the receiver of row 13 are the only programs that need it. The layout of
  12-28 is constrained and signed off at 50 MHz; its slow corner is 88.05 MHz
  (GitHub run 52336112353). Nothing has run at 60 MHz yet at gate level or on a
  board.
- Paper rows are estimates. A row is not settled until a program runs.

## Rerun

```
.venv/bin/python -m pytest tests/test_probe.py tests/test_ws2812*.py tests/test_i2c_read.py tests/test_i2c_late_target.py tests/test_spi_*.py tests/test_i2c_target_program.py tests/test_mdio_controller.py tests/test_swd.py tests/test_jtag.py tests/test_ps2.py tests/test_onewire.py tests/test_ps2_parity.py tests/test_ps2_inhibit.py tests/test_uart_parity.py tests/test_uart_rx_parity.py tests/test_ps2_tx.py tests/test_manchester.py tests/test_link_pulse.py tests/test_can.py tests/test_usb.py tests/test_uart_tx_frames.py tests/test_midi.py tests/test_i2s.py tests/test_ir_nec.py tests/test_dht22.py tests/test_pulse_width.py tests/test_pwm.py tests/test_servo.py tests/test_stepper.py tests/test_wiegand_*.py tests/test_dali.py tests/test_ir_nec_rx.py tests/test_quadrature.py tests/test_dmx512_rx.py tests/test_microwire.py tests/test_pdm_rx.py tests/test_hx711.py tests/test_gamepad.py tests/test_ir_pattern_tx.py tests/test_cec_tx.py tests/test_centronics.py tests/test_spi_parts.py tests/test_i2s_rx.py tests/test_capture.py tests/test_hd44780.py tests/test_lin_slave.py tests/test_lin_listen.py tests/test_dali_query.py tests/test_rc5_rx.py tests/test_bmc_tx.py tests/test_bmc_rx.py tests/test_eth_tx.py tests/test_eth_rx.py tests/test_eth_port.py tests/test_i2c_parts.py tests/test_net_parts.py tests/test_em4100.py -q
```
