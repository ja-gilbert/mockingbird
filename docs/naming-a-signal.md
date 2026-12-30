# Naming an unknown signal

A wire is doing something and nobody has said what. programs/capture.s
measures how long it is low and how long it is high, phase after phase.
mockingbird/identify.py takes those bytes and names what is on the wire, with
its rate and with how sure that is: "UART 115200 baud, 8N1", "CAN 500 kbit/s",
"NEC infrared remote control". When the capture does not carry enough, it says
"cannot tell" and gives the nearest reading beside it. A wrong name costs more
than no name, and the tool is built and judged that way.

Claude wrote the tool, the module that makes its test lines, the tests and
this page at my request; see docs/ai-use.md. The page has how the tool is
used, how it decides, where it ends, what it was tried on and what it got
wrong.

## Using it

    python -m mockingbird.identify 16 capture.txt
    UART 115200 baud, 8N1
    15 bits of evidence, where a name takes 10
      42 frames with the stop bit right, 11 different bytes; 0 wrong

16 is the CLKDIV that the engine ran at. The file has the bytes as the host
popped them, in hex, a line for every piece that has nothing lost inside. In
Python, identify.identify(pieces, clkdiv) names one capture.
identify.search(grab) is for a line that can be captured again: it calls
grab(clkdiv) to run capture.s, begins with CLKDIV 1, takes the next CLKDIV
from what the last capture showed, and stops after seven captures at most.

What it has a name for, and what counts as evidence for each:

| Name | Evidence |
|---|---|
| UART as 8N1, 8N2, 8E1, 8O1, 7N1, 7E1, 7O1, 9N1, 6N1 or 5N1, at either level at rest | the stop bit and the parity bit of every different byte. On top of that LIN (break, 0x55, the identifier's parity, the checksum), Modbus RTU (the CRC) and DMX512 (a break before every 0x00 at 250 kbaud). MIDI is named by its rate alone |
| the data line of a PS/2 device | frames of 8 bits with odd parity at 9.5 to 17 kbit/s |
| CAN | whole frames with the stuffing and the CRC right |
| low-speed USB, D+ or D- | whole packets with SYNC, PID and CRC right |
| Manchester or biphase mark code | every length is one half bit or two, and the single ones between two double ones are even in number. The line does not say which of the two codes it is |
| DALI, Qi, USB Power Delivery | read from those half bits: the sizes of the frames; the parity bits and the checksum; the preamble and the CRC |
| NEC, Sony SIRC, RC-5 and RC-6 remote controls | the leader, the number of bits, the inverted byte of NEC; with the carrier on the line or behind a receiver module |
| DHT humidity sensors | the answer pulse and 40 bits with the checksum right |
| 1-Wire | a reset, a presence pulse, a ROM command, the CRC of a ROM code |
| HDMI CEC | the start bit, the bit times, the end-of-message bit |
| WS2812 LEDs | the bit time and the two high times |
| SENT | the pulse of 56 ticks and the checksum nibble |
| clock, PWM, servo pulses | only when no protocol fits: periods that repeat |

## How it decides

Every reader takes the capture for one protocol and counts the checks of that
protocol that came out right and could have failed. A check that a line with
something else on it passes half of the time is one bit of evidence: a stop
bit, a parity bit. A CRC of 15 bits is 15. The same bytes a second time are no
news and do not count again. A check that fails takes 4 bits off, and what had
to be chosen to make the reading fit costs some too: a rare format, an odd
rate.

A name takes 10 bits, and 5 more than any other protocol has. Below that the
answer is "cannot tell", with the nearest reading and its bits. A clock, a PWM
or servo pulses are named only when no protocol has its 10 bits. The 10 are a
rule of thumb and no proven probability: the tables below are what say how
often a name is wrong.

## What the host does

The tool gets pieces: rows of bytes with nothing lost inside. A host makes
them like this. It pops a byte with every frame of the host port, 196 clocks
at the fastest. capture.s never waits for the host, so a line with a phase
every 200 clocks or slower is followed for as long as it lasts. A faster line
fills the FIFO of 16 bytes, the next byte is lost, and the status of the next
frame says so. The FIFO was full at that moment, so the host knows which bytes
were pushed before the loss: counted from the last frame with a clean status,
that frame's byte and the 15 after it, or the 16 after it when that frame had
found the FIFO empty. It keeps those, clears the engine, starts it again, and
a new piece begins at the next fall of the line. About 17 frames, 67 us, are
not seen in between. When no byte has come for 520 ticks, the host adds a 255
for the phase that the line is still in: that last byte is what shows the
level at rest.

mockingbird/lines.py has this host and capture.s on a line, clock for clock:
pushes(), host() and grab(). It is what the tests below use, and the tests
hold it against the model and against the RTL. The driver for a board,
mockingbird/host.py, does not run capture.s yet; grab() is the description of
what such a host has to do.

## Where it ends

- **One wire.** The tool sees one line. A bus with a clock wire, SPI, I2C,
  JTAG, SWD, MDIO, I2S, cannot be named from one of its wires, and its data
  wire has to be refused. The answer for such a wire is "cannot tell; 97 % of
  the lengths are multiples of 2.5 us, as on the wires of a bus with a clock",
  which is a hint and no name.
- **Resolution.** capture.s looks at the line every 2 ticks, and a tick is
  CLKDIV clocks of 20 ns: 40 ns at CLKDIV 1. Every length is right to 2 ticks,
  and so is the sum of any row of lengths, because no time is lost between
  two.
- **The shortest pulse.** A phase of 5 ticks or more is counted to 2 ticks:
  100 ns at CLKDIV 1. The header of capture.s says 4.5 ticks, and that holds
  for four such phases in a row, as its test has them. In a long row a phase
  under 5 ticks sets the program back by the difference, until two edges pass
  between two looks: 200 phases of 4.5 ticks give 154 bytes. A single pulse
  inside a longer phase is seen from 2 ticks on, with a count of 0. What is
  missed counts as part of the phase around it, and low and high stay in
  step; the header says they are swapped, which the program does not do. Both
  are tests in tests/test_identify.py. The tool wants more room than the
  program: it gives a name only when the shortest length of a capture is over
  6 ticks, 120 ns at CLKDIV 1. A clock is named at CLKDIV 1 only when no
  length is under 10 ticks, so up to about 2 MHz: a clock of 10 MHz, looked
  at every 40 ns, gives the lengths of a slower clock.
- **The longest pulse.** A phase of up to 513 ticks is counted. One of 515 or
  more gives 255, "too long to count": 10.3 us at CLKDIV 1, 0.67 s at the
  largest CLKDIV, 65535. The bytes stay in step with the phases. So one
  capture measures lengths over a range of 1 to 100, and what is longer is
  only known to be long.
- **The line has to come again.** search() begins at CLKDIV 1 and tries up to
  seven CLKDIVs. A line that speaks once gets a name only if the CLKDIV was
  right the first time; otherwise the answer names the CLKDIV to use.
- **A fast line comes in pieces.** A burst of 16 phases is always whole, and a
  longer one as far as the host pops meanwhile. A frame that is longer than a
  piece has no CRC to check. A host that is slower than the port allows gets
  shorter pieces and more wrong answers; "A slower host" below has the
  numbers.
- **What a capture holds.** In every test here the host takes the first 10 s
  of a line, 4,000 lengths and 32 pieces at most for a CLKDIV. A line that
  changes what it carries after that is named by its beginning.
- **The level before the first fall** is not measured: capture.s begins at a
  falling edge.

## What it was tried on

Four kinds of input, and one way of judging them, written down before the
tool was written:

- **right**: the right protocol, its rate within 2 %, and every detail that
  the answer states, such as data bits and parity;
- **not named**: "cannot tell" for a line the tool has a name for. A miss, no
  error. A line that only repeats, a UART that sends one byte over and over,
  may be called a clock with its rate and counts as not named too;
- **wrong**: another protocol, a wrong rate or detail, or any protocol name
  for a line that has to be refused.

Every line goes through search(), with capture.s and the host as above and a
host that takes a frame every 196 clocks. The tool is never told what a line
is.

### Lines made by the programs of this repository

mockingbird/lines.py draws a line at random: a transmitter program of this
repository runs on the model with random data and a random rate, with a
device beside it where the protocol needs one. SENT and the PS/2 device have
no transmitter here; their lines are built by the modules that the tests of
capture.s and of the PS/2 receivers use. 200 draws of each function, with a
seed that had not been used before this version of the tool was frozen:

                      lines  right  not named  wrong
    1-Wire              200    200          0      0
    CAN                 200    188         12      0
    CEC                 200    187         13      0
    DALI                200    200          0      0
    DHT                 200    200          0      0
    Manchester          200    180         20      0
    NEC                 200    200          0      0
    PS/2 data            94     58         36      0
    PWM                 200    199          1      0
    Qi                   92     92          0      0
    RC-5                 71     71          0      0
    RC-6                 70     70          0      0
    SENT                200    200          0      0
    SIRC                 59     59          0      0
    UART                400    390         10      0
    USB PD              108    108          0      0
    USB low speed       200    200          0      0
    WS2812              200    196          4      0
    clock               306    306          0      0
    servo               200    200          0      0
    all               3,600  3,504         96      0

    python -m mockingbird.lines 12 200 known

prints it, in about two minutes on four cores. The misses are short captures
and fast lines: one or two bytes from a PS/2 device, a UART that sent few
different bytes, CEC messages of a single block, LEDs that are all off, and
Manchester from 625 kbit/s and CAN at 1 Mbit/s, which reach the host in
pieces. With seed 11, which the version before had been run on, it is 3,500
right, 99 not named and 1 wrong:
a UART line whose few bytes all have an even number of ones, answered "7E
with one or more stop bits, or 8N with one or more stop bits with an even
number of ones in each of these bytes". The line is 8N1, so the second half
is true, and the rule counts it as wrong.

These are new lines of kinds that the tool was built with, since the
functions that draw them were written beside it. The recordings below are the
input that nobody here made.

### Lines it has to refuse

1,000 draws of each of five functions, same seed:

                                            lines  right  not named  wrong
    data and select wires of a bus            644    644          0      0
    clock and strobe wires of a bus           356    184        172      0
    noise                                   1,000    999          0      1
    random bits                             1,000  1,000          0      0
    made-up pulse codes                     1,000  1,000          0      0
    codes and protocols it does not know    1,000  1,000          0      0
    all                                     5,000  4,827        172      1

    python -m mockingbird.lines 12 1000 nothing

The bus wires are those of the programs for I2C, SPI in four modes, JTAG, SWD,
MDIO, Microwire, I2S, PDM, the HX711, the HD44780, Centronics, the gamepad and
Wiegand. Right for a data wire is "cannot tell"; five that only repeat were
called a clock or a PWM with their rate, which is what they are. Right for a
clock wire is a clock with its rate, and "cannot tell" is a miss: half of
them run only while a transfer lasts, in bursts that the tool does not call a
clock. Noise is random lengths of three kinds. Random bits
are streams without a clock or a frame, bursts of 8 to 32 bits, a start bit
before random bits, and a preamble of 0101 before them. The codes it does not
know are 8b10b-like, MFM, Miller, RZ, Morse, DCC, J1850 VPW, PT2262, and CAN
frames with a wrong CRC.

The wrong one: random noise of 2,126 lengths, called 1-Wire with 11 bits. A
low phase too long to count was taken for the reset pulse, the two lengths
after it fitted the pause and the presence pulse, and the low phases after
those happened to read 0x55, one of six ROM commands. The reader gives 11
bits for one such exchange, which is too many where the reset is not
measured. It is left as it was found. With seed 11 it is also one wrong in
5,000: a select wire that pulses evenly, called a clock.

Of the 4,644 lines that are no clock wires, 4,528 had no protocol reading
with any evidence at all in the capture that search() settled on, 105 had one
with 1 to 4 bits, 10 with 5 to 9, and the one above with more.

### Recordings of real devices

The sigrok project keeps recordings that logic analyzers made at real devices
([sigrok-dumps](https://github.com/sigrokproject/sigrok-dumps), commit
0ad13477). 125 of its files were used while the tool was written. The other
893 were left closed: before any waveform of them was read, the first version
of the tool was frozen, and then the right answer for every one of their
channels was written down from the folder names, the README files and the
channel names. Then came one run. A recording is played to capture.s and the
host as above, its first 10 s.

The 893 files have 5,041 channels with samples. 1,028 of them have fewer than
8 edges and were all refused. For 1,901 the notes do not say what is on them;
they are not counted. That leaves 2,112:

                       the one run, first version    the version here
                lines  right check  none wrong    right check  none wrong
    UART          316    127    91    77    21      134    89    77    16
    Manchester     24     20     0     3     1       20     0     3     1
    WS2812         14      3     0    11     0       12     0     2     0
    USB low speed  12     12     0     0     0       12     0     0     0
    USB PD         10      4     0     4     2        8     0     0     2
    1-Wire          9      9     0     0     0        9     0     0     0
    RC-6            6      3     0     3     0        5     0     1     0
    CEC             5      5     0     0     0        5     0     0     0
    SIRC            2      2     0     0     0        2     0     0     0
    Qi              2      0     0     1     1        1     0     0     1
    SENT            1      0     0     1     0        0     0     1     0
    clock wires   524    132     0   376    16      151     0   368     5
    pulses        162    161     0     0     1      161     0     0     1
    to refuse   1,025  1,016     0     0     9    1,021     0     0     4
    all         2,112  1,494    91   476    51    1,541    89   452    30

"none" is not named. "check" is a UART answer for a line whose notes give no
rate or format: sigrok's own UART decoder was then run at the rate and format
the tool had said, and it read 90 of the 91 lines, and 88 of the 89, with
fewer than one frame in twenty in error. "pulses" are wires that may repeat,
a frame sync or a step output: a clock with the rate that the recording has
is right for them, and so is "cannot tell".

**The one run: 51 wrong.** By cause:

- 10 clock wires of SPI buses at 10 MHz and more, faster than capture.s can
  follow, came out as clocks of 2.5 to 3.3 MHz.
- 8 lines were called Manchester: a JTAG clock that changes its speed, a Bose
  remote control twice, three lines of an infrared UART bridge, a Qi
  receiver, and a DSI dimmer at half the rate that the table of answers had.
- 8 UART lines had a wrong format: 8N2 for 8N1 twice, 7E1 for 8N1 on four
  lines of the infrared bridge, 7E1 inverted for 8N1 once, and 7O1 where the
  note says 7E1.
- 5 lines to refuse were called UART: three on the infrared side of that
  bridge, a JTAG clock, and the data wire of a bit-banged SPI.
- 10 UART lines had a rate more than 2 % from the note: six of a PN532 and
  four files of MIDI that were made by hand.
- 2 select wires were called a clock in bursts of 8.
- 8 more: a UART called PWM, two SD card clocks, a square wave on two
  channels, an address wire of an LED matrix, and two USB PD lines at a rate
  2.3 % under the table's.

**After the repairs: 30 wrong.** The tool was repaired with these recordings
in view, so the right half of the table is no blind result, and it is here
beside the first and not in its place. What was changed: a clock at CLKDIV 1
is named only when no length is under 10 ticks; a stop bit counts in full
only where the next start bit follows after whole bit times; an odd baud rate
costs more; Manchester alone needs 6 bits more; Qi and USB PD are read
between whatever else is on the line; WS2812 high times may differ by 150 ns
as the data sheet has it; two stop bits are said only if no frame follows
after one; a 7E1 or 7O1 answer on fewer than 10 different bytes names 8N1
beside it; the host adds the 255 for the line at rest; and a UART is called
inverted only where a pause shows the level at rest. The one run also had a
simpler host, which kept every byte up to the loss; the right half is with
the host as described above, and with the simpler one it is 29 wrong.

Of the 30, 18 are wrong by the rule and right by the recording, which was
then measured:

- the six PN532 lines: the note says 106000 baud, the tool 115200, and
  sigrok's decoder reads them at 115200 with at most 3 errors in up to 190
  frames;
- the meter with 7O1: 66 frames, no parity error; the note's 7E1 does not fit;
- the square wave: phases of 498 and 502 us, so 1 kHz as the tool says; the
  file's name says 100 kHz;
- the DSI dimmer: half bits of 833 us, so 600 bit/s;
- the Qi receiver: half bits of 270 us, 1.84 kbit/s, 8 % under the standard;
- the two USB PD lines: 293 kbit/s, inside the 270 to 330 of the standard;
- the two SD card clocks: 344 kHz while the card is identified, which is the
  part of them that capture.s can follow;
- the address wire of the LED matrix: phases of 276 us, with glitches of
  under 0.2 us between them that capture.s does not see at that CLKDIV;
- two MIDI files made by hand with bits of 30 and 40 us: the name says 31250
  baud, the rate measured is 2.2 % above it.

The other 12 are the tool's:

- 6 lines of one infrared UART bridge that sends the ten bytes 0x11, 0x22 up
  to 0xAA as 8N1. Every one of them has an even number of ones, so they read
  as 7E1 as well, and with ten different bytes the tool no longer names 8N1
  beside it;
- 4 lines on the infrared side of the same bridge, which carry short pulses
  and no UART frames, called UART;
- a UART whose recording begins with 2,470 phases of 2 and 3 us before the
  first byte: called a PWM of 200 kHz, which is its beginning;
- a JTAG clock that runs at 1 and at 2 MHz, called Manchester.

### The stored recordings

tests/recordings had 32 of sigrok's recordings on 12-28, and
tests/test_identify_recordings.py runs the tool on every channel of them that
moves, 49 lines, with the answer it has to give written beside each: 40
right, 9 not named, none wrong. None of the 32 is new to the tool: 17 are
from the files it was written with and 15 from the run after which it was
repaired. The test keeps those answers from changing unseen.

### On the chip

test/test_identify_chip.py runs capture.s on the RTL and pops through the
host port, a frame every 196 clocks, with the rule above for a lost byte.
Four drawn lines: a UART at 921600 baud, low-speed USB, CAN at 1 Mbit/s and
an 8b10b-like code. The bytes of the chip are those of lines.py, piece for
piece, and the tool names the first three from them and refuses the fourth.
A fifth test holds the three clock numbers of the port that lines.py counts
with, the first clock of a started program and the clocks at which a frame
takes the status and pops, against 120 frames of the RTL; each of them one
clock off gives other frames. A scratch run on the RTL with 196 bursts,
each a clock later than the one before, 5,292 frames, left only these three
numbers.

### A slower host

All numbers above are for a host that pops as fast as the port allows. A
slower one gets shorter pieces of a fast line, and the tool was not built for
that. The 3,600 lines of the first table again:

                                        right  not named  wrong
    a frame every 196 clocks, 3.9 us    3,504         96      0
    a frame every 1,500 clocks, 30 us   3,035        526     39
    a frame every 15,000 clocks, 0.3 ms 2,019      1,562     19

Of the 39, 28 are USB PD lines called "Manchester or biphase mark code, 297.6
kbit/s": the code under USB PD at the right rate, and wrong by the rule. 8
are WS2812 lines called a clock in bursts that is high for 32 % of the time,
as their zeros are. Of the 19, 14 are UART formats, such as 8O1 for the 8N2
of DMX512, and 4 are RC-6 lines called a clock of 35.3 kHz, their carrier.
Of the 5,000 lines to refuse, two get a name at 30 us where one did. A host
on a serial line of 1 Mbaud, with three bytes for a frame, is the middle row
at best.

## What is not shown

- No board. Every line here is played to capture.s on the model, on the RTL,
  or to lines.py, which the tests hold against both. Nothing was measured on
  a pin.
- Nothing that runs capture.s on a board. mockingbird/host.py, the driver of
  the Arty wrapper, has no such loop yet. lines.grab() is what one has to do;
  the middle row above says what a slow one would get.
- The scripts for the 893 recordings, the table of right answers, the player
  and the judge, are not in this repository. The numbers in that table are
  their output, and the first version of the tool, the one of the blind run,
  is in the history of mockingbird/identify.py.
- The judge of the drawn lines does not check the level at rest of a UART. In
  the first table, 4 of the 394 UART answers say "or inverted: no pause shows
  the level at rest", and none says inverted.
- 10 bits and the prices of the readers were set by hand. Nothing proves that
  a wrong name is as rare as the tables found it.
- Rates above those in the tests: the fastest lines named are low-speed USB
  at 1.5 Mbit/s, Manchester at 3.1 Mbit/s, CAN at 1 Mbit/s and a UART at
  921600 baud.
- Buses with more than one wire, and analog signals.

## The record

Three versions of the tool were frozen, each before the run it is named for.
They are the first three commits of mockingbird/identify.py, with these
SHA-256 sums:

    before the 893 recordings were opened; the one run, and seed 11
    c4eeffa9f6465e8be824c6fe5d87023d0933ca9cb8d07050418b1fd9df95f8e1
    after the repairs; seed 11
    4f319c835fd14ac94a826a1385a7183bef4b722c7f60df4d8afa33bafd55409c
    the level at rest; seed 12, and the version here
    55be83df2bc6140102247a54d3c84d3ee617354eec1c9d37ea384e56732985b2

    git log --reverse --format=%h mockingbird/identify.py
    git show <commit>:mockingbird/identify.py | sha256sum

Seeds 1 to 9 were used while the tool was written. To see the tables again:

    python -m mockingbird.lines 12 200 known
    python -m mockingbird.lines 12 1000 nothing
    python -m pytest tests/test_identify.py tests/test_identify_recordings.py
    cd test && make COCOTB_TEST_MODULES=test_identify_chip
