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
| UART with 5 to 9 data bits, no, even or odd parity, 1 or 2 stop bits, at either level at rest | the stop bit and the parity bit of every different byte. Where two formats give the same line, the answer has both; see "Where it ends". On top of that LIN (break, 0x55, the identifier's parity, the checksum), Modbus RTU (the CRC) and DMX512 (a break before every 0x00 at 250 kbaud). MIDI is named by its rate alone |
| the data line of a PS/2 device | frames of 8 bits with odd parity at 9.5 to 17 kbit/s |
| CAN | whole frames with the stuffing and the CRC right |
| low-speed USB, D+ or D- | whole packets with SYNC, PID and CRC right |
| Manchester or biphase mark code | every length is one half bit or two, and the single ones between two double ones are even in number. The line does not say which of the two codes it is |
| DALI, Qi, USB Power Delivery | read from those half bits: the sizes of the frames; the parity bits and the checksum; the preamble and the CRC |
| NEC, Sony SIRC, RC-5 and RC-6 remote controls | the leader, the number of bits, the inverted byte of NEC; with the carrier on the line or behind a receiver module |
| Samsung, Sanyo and JVC remote controls | the leader and the number of bits, and nothing else: these three have no check here |
| DHT humidity sensors | the answer pulse and 40 bits with the checksum right |
| 1-Wire | a reset, a presence pulse, a ROM command, the CRC of a ROM code |
| HDMI CEC | the start bit, the bit times, the end-of-message bit |
| WS2812 LEDs | the bit time and the two high times |
| SENT | the pulse of 56 ticks and the checksum nibble |
| clock, PWM, servo pulses | only when no protocol fits: periods that repeat |

That is 23 names: UART, PS/2, CAN, low-speed USB, Manchester, DALI, Qi, USB
PD, NEC, Samsung, Sanyo, JVC, SIRC, RC-5, RC-6, DHT, 1-Wire, CEC, WS2812,
SENT, clock, PWM and servo. tests/test_identify_names.py has a line made by
hand for each of them and for each UART format.

## How it decides

Every reader takes the capture for one protocol and counts the checks of that
protocol that came out right and could have failed. A check that a line with
something else on it passes half of the time is one bit of evidence: a stop
bit, a parity bit. A CRC of 15 bits is 15. The same bytes a second time are no
news and do not count again. A check that fails takes 4 bits off, and what had
to be chosen to make the reading fit costs some too: a rare format, an odd
rate.

A name takes 10 bits, and 5 more than any other reading of the line has,
whether that one has 10 bits itself or not. Below that the answer is "cannot
tell", with the nearest reading and its bits, or with the two names that are
too close. One reading is not held against another: Manchester against RC-5,
RC-6, DALI, Qi or USB PD, which are made of that code, so that the line always
reads as Manchester too. A clock, a PWM or servo pulses are named only when no
protocol has its 10 bits. The 10 are a rule of thumb and no proven
probability: the tables below are what say how often a name is wrong.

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
hold it against the model and against the RTL. mockingbird/grab.py is this
host for a board, through the driver of the Arty wrapper, mockingbird/host.py.
It ends a capture at the first rest of 0.25 s, which the host of the tests does
not; "A host for a board" below has that and what such a link costs.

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
  100 ns at CLKDIV 1. A shorter one sets the program back by what it lacks of
  5 ticks, until two edges pass between two looks: six phases of 4.5 ticks in
  a row are all seen, and 200 of them give 154 bytes. A single pulse between
  phases of 5 ticks or more is seen from 2 ticks on, with a count of 0. What
  is missed counts as part of the phase around it, and low and high stay in
  step. Until 12-31 the header of capture.s said 4.5 ticks and that low and
  high are then swapped; it says this now, and tests/test_capture.py and
  tests/test_identify.py hold it. The tool wants more room than the program:
  it gives a name only when the shortest length of a capture is over 6 ticks,
  120 ns at CLKDIV 1. A clock is named at CLKDIV 1 only when no length is
  under 10 ticks, so up to about 2 MHz: a clock of 10 MHz, looked at every 40
  ns, gives the lengths of a slower clock.
- **UART formats that are the same line.** The line does not always say
  which format it carries, and then the answer has both readings:
  - a second stop bit is a pause of one bit after every byte: "8N2, or 8N1
    with a pause after every byte". When no byte follows another at once and
    fewer than three follow after one bit, it is "8N with one or more stop
    bits";
  - 7 data bits, even parity and 2 stop bits are bit for bit 8 data bits with
    odd parity and 1 stop bit, for bytes that all have an even number of
    ones: "7E2, or 8O1". The same for 7O2 and 8E1, and for 7E1 or 7O1 with a
    pause after every byte. The reading with 7 data bits comes first when ten
    different bytes show it, and second with fewer;
  - a top bit that is 1 in every byte may be a stop bit: "8N1, or 7N2", and
    the same for 7 and 6 data bits;
  - 7 data bits with a parity bit are 8 data bits without, if all bytes have
    that parity: with fewer than ten different bytes the answer is "7E1, or
    8N1 with an even number of ones in each of these bytes", with ten or more
    it is 7E1 alone.

  Until the fourth version the tool gave one of the two and no hint of the
  other: a line of 7E2 was called 8O1 in 30 of 30 tries of the reviewer of
  this pull request, and 8N1 with a pause of a bit after every byte 8N2. What
  the answer still does not say: 5N1 with a pause after every byte is
  answered "6N1, or 5N2", and the same holds for any format that is one bit
  shorter than another with a pause; 9 data bits whose last one is the
  parity of the others are 8E1 or 8O1 to the tool.
- **A usual rate** is printed only when the measured one is within 2 % of it:
  115200 for 117000, and 117850 as it is. The rate measured on a short capture
  can be off by a tenth of a percent and more, so a line that is 2.1 % from a
  usual rate is now and then printed with it, and the rule below counts that
  as wrong: PS/2 lines of 14,706 bit/s, printed as "UART 14400 baud", in the
  tables below. A limit of 1.5 % was tried to rule that out. On the 893
  recordings it lost six right names and made two wrong ones, all of a scale
  whose UART runs 1.7 % fast, at 1,221 and 9,761 baud, the faster one then
  called the data line of a PS/2 device; so the limit is 2 %. The same limit
  holds for the rates of CAN. - **Remote controls without a check.** Samsung,
  Sanyo and JVC are named by their leader and their number of bits. JVC has 16
  bits and nothing that could fail, so any code with a leader of about 8.4 and
  4.2 ms, to 12 and 15 %, and 16 bits of pause lengths gets its name; seed 77
  of the second table below has such a case. No program of this repository
  sends these three, so the first table has no line of them. - **The repeat
  code of NEC alone**, from a key that was held before the capture began, is
  named only when the pause to the next repeat can be counted in the same
  capture as the burst of 0.56 ms. The 96 ms of a real remote control cannot,
  at any CLKDIV, so such a line is not named. - **The longest pulse.** A phase
  of up to 513 ticks is counted. One of 515 or more gives 255, "too long to
  count": 10.3 us at CLKDIV 1, 0.67 s at the largest CLKDIV, 65535. The bytes
  stay in step with the phases. So one capture measures lengths over a range
  of 1 to 100, and what is longer is only known to be long. - **The line has
  to come again.** search() begins at CLKDIV 1 and tries up to seven CLKDIVs.
  A line that speaks once gets a name only if the CLKDIV was right the first
  time; otherwise the answer names the CLKDIV to use. - **A fast line comes in
  pieces.** A burst of 16 phases is always whole, and a longer one as far as
  the host pops meanwhile. A frame that is longer than a piece has no CRC to
  check. A host that is slower than the port allows gets shorter pieces and
  more wrong answers; "A slower host" below has the numbers. - **What a
  capture holds.** In every test here the host takes the first 10 s of a line,
  4,000 lengths and 32 pieces at most for a CLKDIV. A line that changes what
  it carries after that is named by its beginning. The host for a board takes
  less of a line that rests: "A host for a board". - **The level before the
  first fall** is not measured: capture.s begins at a falling edge.

## What it was tried on

Four kinds of input, and one way of judging them, written down before the
tool was written:

- **right**: the right protocol, the rate that the answer prints within 2 %,
  and every detail that the answer states. For a UART: the format that was
  sent, or the one that is the same line with the other number of stop bits,
  is among those in the answer; another number of data bits or another
  parity is not taken for it;
- **not named**: "cannot tell" for a line the tool has a name for. A miss, no
  error. A line that only repeats, a UART that sends one byte over and over,
  may be called a clock with its rate and counts as not named too;
- **wrong**: another protocol, a wrong rate or detail, or any protocol name
  for a line that has to be refused.

Three things the judge of the drawn lines lets pass, each counted below its
table: a clock, a PWM signal and servo pulses are taken for each other when
the rate is right, because a PWM signal of 50 % is a clock; "UART 8O1, or the
data line of a PS/2 device" is right for a PS/2 data line, if the rate is; and
a line with fewer than three edges is counted as refused without a run,
because there is nothing to capture.

Every other line goes through search(), with capture.s and the host as above
and a host that takes a frame every 196 clocks. The tool is never told what a
line is.

The judge was "the measured rate within 2 %" until the fourth version, while
the answer printed the nearest usual rate within 2.5 %. So three PS/2 lines
of 14.1 and 14.7 kbit/s in the third version's table were printed as "UART
14400 baud" and counted right: by the printed rate that table was 3,501
right, 96 not named and 3 wrong, and not "none wrong" as this page said. The
fourth version prints a usual rate only within 2 % of the measured one.

### Lines made by the programs of this repository

mockingbird/lines.py draws a line at random: a transmitter program of this
repository runs on the model with random data and a random rate, with a
device beside it where the protocol needs one. SENT and the PS/2 device have
no transmitter here; their lines are built by the modules that the tests of
capture.s and of the PS/2 receivers use. One more function draws UARTs by
hand in 15 formats, 5 to 9 data bits, each parity, 1 and 2 stop bits, with
pauses of no, one or several bits, because the programs send 8N1, 8E1 and 8N2
only. 200 draws of each of the 19 functions, seed 12:

                      lines  right  not named  wrong
    1-Wire              200    200          0      0
    CAN                 200    188         12      0
    CEC                 200    187         13      0
    DALI                200    200          0      0
    DHT                 200    200          0      0
    Manchester          200    180         20      0
    NEC                 200    200          0      0
    PS/2 data            94     56         36      2
    PWM                 200    199          1      0
    Qi                   92     92          0      0
    RC-5                 71     71          0      0
    RC-6                 70     70          0      0
    SENT                200    200          0      0
    SIRC                 59     59          0      0
    UART                600    566         34      0
    USB PD              108    108          0      0
    USB low speed       200    200          0      0
    WS2812              200    196          4      0
    clock               306    306          0      0
    servo               200    200          0      0
    all               3,800  3,678        120      2

    python -m mockingbird.lines 12 200 known

prints it, in about two minutes on four cores. The misses are short captures
and fast lines: one or two bytes from a PS/2 device, a UART that sent few
different bytes, CEC messages of a single block, LEDs that are all off, and
Manchester from 625 kbit/s and CAN at 1 Mbit/s, which reach the host in
pieces.

The two wrong are PS/2 data lines of 14,706 bit/s, answered "UART 14400 baud,
8O1, or the data line of a PS/2 device". The rate measured was just inside 2
% of 14400, and the line's own is 2.1 % from it.

Of the 600 UART lines, 200 are the ones drawn by hand: 176 right, 24 not
named, none wrong. The 24 are frames of 5, 6 and 7 data bits without parity
in 18 cases, which carry little that could fail. 349 of the 566 right UART
answers give more than one format.

What the judge let pass here: of the 199 PWM lines that are right, 15 were
called a clock and 3 servo pulses; 1 of the 56 PS/2 lines that are right was
answered "UART 10400 baud, 8O1, or the data line of a PS/2 device".

Seed 12 was new to the third version, and the fourth was made with this
table in view. On the 3,600 lines of the 18 older functions the third
version had 3,504 right, 96 not named and none wrong by the measured rate,
which is 3,501, 96 and 3 by the printed one; the fourth has 3,502, 96 and 2.
Three more seeds, 3,800 lines each:

                                              right  not named  wrong
    13, which no version had been run on      3,667        132      1
    11, run before on the second and third    3,673        125      2
    77, the reviewer's, run on the third      3,657        142      1

The four wrong ones of these seeds are again PS/2 lines of 14,706 bit/s
printed as 14400.

These are new lines of kinds that the tool was built with, since the
functions that draw them were written beside it. The recordings below are the
input that nobody here made.

### Lines it has to refuse

1,000 draws of each of five functions, seed 12:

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
called a clock or a PWM with their rate, which is what they are, and ten have
fewer than three edges and were not run. Right for a clock wire is a clock
with its rate, and "cannot tell" is a miss: half of them run only while a
transfer lasts, in bursts that the tool does not call a clock. Noise is random
lengths of three kinds. Random bits are streams without a clock or a frame,
bursts of 8 to 32 bits, a start bit before random bits, and a preamble of 0101
before them. The codes it does not know are 8b10b-like, MFM, Miller, RZ,
Morse, DCC, J1850 VPW, PT2262, and CAN frames with a wrong CRC.

The wrong one: random noise of 2,126 lengths, called 1-Wire with 11 bits. A
low phase too long to count was taken for the reset pulse, the two lengths
after it fitted the pause and the presence pulse, and the low phases after
those happened to read 0x55, one of six ROM commands. The reader gives 11
bits for one such exchange, which is too many where the reset is not
measured. It is left as it was found.

Of the 4,644 lines that are no clock wires, 4,536 had no protocol reading
with one bit of evidence in the capture that search() settled on, 98 had one
with 1 to 4 bits, 9 with 5 to 9, and the one above with more.

The other seeds, 5,000 lines each:

                                              right  not named  wrong
    13, which no version had been run on      4,853        146      1
    11                                        4,819        180      1
    77, the reviewer's                        4,857        141      2

Seeds 13 and 11: a select wire of Microwire that pulses evenly, called a
clock. Seed 77: another such wire, and a made-up code of pulses with a leader
of 7.5 and 4.7 ms and 16 bits, called "JVC infrared remote control" with 53
bits of evidence; JVC has 8.4 and 4.2 ms. JVC has no check, as "Where it
ends" says, and the tool is left as it was found.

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

Of the 30, 18 are explained by the recording, which was then measured. In 15
the answer is what the recording holds, where its note or the rate in the
table of answers says something else: the PN532, the meter, the square wave,
the dimmer, the Qi receiver, USB PD and MIDI below. In 3 the answer is true
of the part of the line that capture.s can follow, and not of the whole: the
SD card clocks and the address wire.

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
- two MIDI files made by hand with bits of 30 and 40 us: the rate measured is
  2.2 % above 31250 baud. The third version printed 31250, the fourth prints
  the 31972 and 31938 that it measured, and the rule counts both as wrong.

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

**The fourth version: the same 30.** It was made after the review of this
pull request and run on the same 893 files, with the judge now going by the
printed rate. Every line has the verdict it had: 1,541 right, 89 to check,
452 not named, 30 wrong. No name changed. The text of 32 answers changed:
25 name a second UART format beside the first; four print the rate they
measured where the third version had printed the usual one 2.2 to 2.4 %
away, the two MIDI files and two lines of a CNC controller at 117,900 baud;
and three "cannot tell" answers give another nearest reading. sigrok's
decoder was not run again: it had read 88 of the 89 lines at the rate and
format of the third version's answers, and the fourth gives the same rate
for 87 of those, all but the CNC controller's, and the same first format for
all.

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
that. The 3,800 lines of the first table again:

                                        right  not named  wrong
    a frame every 196 clocks, 3.9 us    3,678        120      2
    a frame every 1,500 clocks, 30 us   3,202        556     42
    a frame every 15,000 clocks, 0.3 ms 2,119      1,660     21

    python -m mockingbird.lines 12 200 known frame=1500

Of the 42, 28 are USB PD lines called "Manchester or biphase mark code" at
their own rate, 297.6 kbit/s: the code under USB PD, and wrong by the rule. 8
are WS2812 lines called a clock in bursts that is high for 32 % of the time,
as their zeros are. 3 are hand-drawn UART formats, 2 the PS/2 lines of the
first row, and 1 is Manchester called a clock. Of the 21, 14 are UART formats,
such as 8O1 for the 8N2 of DMX512, 4 are RC-6 lines called a clock of 35.3
kHz, their carrier, 2 the PS/2 lines and 1 Manchester called a clock. Of the
5,000 lines to refuse, two get a name at 30 us where one did. A host on a
serial line of 1 Mbaud, with three bytes for a frame, is the middle row at
best; the next part has such a host.

### A host for a board

mockingbird/grab.py is that host for a board. Grab runs capture.s on an engine
behind a link as mockingbird/host.py, the driver of the Arty wrapper, has them:
an object with frames(), which sends frames back to back and gives the reply of
each.

    python -m mockingbird.grab PORT [engine] [quiet=0.25]

runs the search on the line at input 0 of the chip behind that serial port and
prints the answer. On the Arty, input 0 is jc[0] while sw[1] is down. It has
not run on a board. tests/test_grab.py runs it through the driver and the
stand-in port of tests/bridge_model.py, which has the model of the chip behind
it: a UART line at input 0 gets its name there. The link without a chip that
the next table was made with, grab.OnALine, answers as the model does, frame
for frame, with slow frames and with pauses; and with one frame in a call and
the fastest frames, Grab's pieces are those of lines.grab().

In one thing Grab is not the host of the tests. Its capture ends when the line
has rested for 0.25 s, where lines.grab() goes on to the end of its 10 s. So a
line that sends short messages with longer rests between them gives one message
to a capture. A UART of 9600 baud with twelve messages of four or five
characters is named with 0.2 s from one message to the next, and is "cannot
tell" with 0.3 s; with quiet=0.4 on the command line it is named again. Under
a "cannot tell" from a capture that ended at a rest, the command line says so
and names the setting. On a line where nothing moves the answer comes after
four captures of 10 s, counted in frames: 40 s with no pause between two calls
of the link, 82 s with pauses of 2 ms and 373 s with pauses of 16 ms.

A serial link costs three things. A frame takes 30 us at 1,000,000 baud. The
driver sends 64 frames and reads their replies before it sends more, so Grab
learns of a lost byte after the call, and the frames of that call that come
after the end of a piece bring nothing. And the PC gets the replies late: an
FTDI chip hands over what it has received when a packet is full or when its
latency timer runs out, which is 16 ms as delivered (FTDI's notes AN232B-04,
section 3.1, and TN_103, section 2.2). It can be set lower: AN232B-04, section
3.2, says to any value from 1 to 255 ms, and FTDI's page on its function
FT_SetLatencyTimer gives 2 to 255 ms. These were read on 1-1 through a tool
that quotes the documents, and nothing of this was measured on the Arty. The
3,800 lines again, through Grab, with pauses that are assumed:

    30 us a frame, 64 in a call       right  not named  wrong
    no pause between two calls        2,884        910      6
    1 to 3 ms between two calls       2,377      1,419      4
    16 ms between two calls           1,467      2,107    226

    python -m mockingbird.grab lines 12 200 known pause=1:3

With no pause this host has 2,884 lines right where the middle row of "A slower
host" has 3,202, and 6 wrong where that one has 42. It learns of a lost byte
only after a call of 64 frames, and begins the next piece then. During a pause
the FIFO fills and a byte is lost, so a piece is what was popped before the
pause and the 15 or 16 bytes that were whole after it. Of the 226, 165 are DALI
lines and 22 are Qi lines called "Manchester or biphase mark code" at their own
rate, 30 are Qi lines called a clock of 2 kHz, which their preamble is, 8 are
UART formats and one is a low-speed USB line called a clock. The tool says DALI
only when six in ten of the rows of half bits that it reads are whole frames.
The captures behind the 165 answers have 644 pieces, 583 of which ended at a
lost byte: 62 of them are 16 lengths long, 340 longer than 20, the longest 61.
Of their 897 different rows, 165 are whole frames, and 58 of the lines have
none. Of the 5,000 lines to refuse, 75 get a wrong name with pauses of 1 to 3
ms and 74 with 16 ms, where 5 do with no pause; 67 of the 75 are lines of DCC,
the code of model railways, called "Manchester or biphase mark code". Another
181 of the 5,000 get a name that is right, a clock wire called a clock or a
PWM.

Grab records when a byte was lost in a capture, and the command line then says
under the answer that the link was too slow for this line. Every piece but the
last of a capture ends at a lost byte, so that is every capture of two pieces
and more, and one of a single piece that ended so. With pauses of 16 ms the
warning stands under 225 of the 226 wrong answers and under 998 of the 1,467
right ones; with pauses of 1 to 3 ms under all 75 wrong names for lines to
refuse, under 1 of the 4 wrong answers and under 1,055 of the 2,377 right ones.
With no pause it says little: it stands under 3 of the 6 wrong answers and
under 668 of the 2,884 right ones. With the timer at 16 ms, of the 1,223
answers under the warning that the table counts as right or wrong, 225 are
wrong; of the 470 without it, one is.

The rows of these tables were made with Python 3.11, which the jobs use. With
Python 3.12 and with 3.13, 4 of the first 285 rows of the 16 ms table have
another CLKDIV or another digit in the text, and none has another verdict.

What would cure it:

- **The pauses** are the PC's and the driver's: the latency timer set down, or
  a driver that reads while it writes. mockingbird/host.py does neither today.
- **Speed** helps only close to the port's own limit. With the host of "A
  slower host", which begins a piece again in the frame after its last byte, a
  frame every 300 clocks, three bytes at 5 Mbaud, has 3,635 of the 3,800 lines
  right and 2 wrong, the two PS/2 lines of the first table; one every 500
  clocks, 3 Mbaud, has 3,534 right and 46 wrong (python -m mockingbird.lines 12
  200 known frame=300). The bridge of the wrapper is made for 1,000,000 baud.
- **Depth.** The limit is the FIFO of 16 bytes of the chip as it is on 12-31: a
  piece of a fast line is what the FIFO held when a byte was lost. With 112
  bytes in the place of 16 in the host of "A slower host", which is not Grab, a
  frame every 1,500 clocks has 3,637 of the 3,800 lines right, 160 not named
  and 3 wrong, where the middle row of that table has 3,202, 556 and 42. No
  such buffer is built here, and that run cannot be made again from this
  repository: its script puts another function in the place of lines.host().

## What is not shown

- No board. Every line here is played to capture.s on the model, on the RTL,
  or to lines.py, which the tests hold against both. Nothing was measured on
  a pin.
- The host for a board, mockingbird/grab.py, has not met a board or a real
  serial port: only the model of the chip, a link without a chip and the
  stand-in port of the tests. The pauses in "A host for a board" are assumed,
  not measured.
- The scripts for the 893 recordings, the table of right answers, the player
  and the judge, are not in this repository. The numbers in that table are
  their output, and the first version of the tool, the one of the blind run,
  is in the history of mockingbird/identify.py.
- Five more figures cannot be made again from this repository: what sigrok's
  UART decoder read on the 91 and the 89 lines to check, the measurements of
  the 18 recordings above, the scratch run on the RTL with 196 bursts, the run
  with a FIFO of 112 bytes in "A host for a board", and the reviewer's 30
  tries of each UART format, which tests/test_identify_names.py now has as
  one try each.
- The judge of the drawn lines does not check the level at rest of a UART. In
  the first table, 4 of the 566 UART answers say "or inverted: no pause shows
  the level at rest", and none says inverted.
- 10 bits and the prices of the readers were set by hand. Nothing proves that
  a wrong name is as rare as the tables found it.
- Rates above those in the tests: the fastest lines named are low-speed USB
  at 1.5 Mbit/s, Manchester at 3.1 Mbit/s, CAN at 1 Mbit/s and a UART at
  921600 baud.
- Buses with more than one wire, and analog signals.

## The record

The tool has four versions. The first three were frozen, each before the run
it is named for. The fourth was made on 12-30, after the review of this pull
request, with every table above in view: both formats of a UART where the
line is the same, a usual rate only within 2 %, and the margin of 5 bits
against every other reading and not only against those with 10. They are the
first four commits of mockingbird/identify.py, with these SHA-256 sums:

    before the 893 recordings were opened; the one run, and seed 11
    c4eeffa9f6465e8be824c6fe5d87023d0933ca9cb8d07050418b1fd9df95f8e1
    after the repairs; seed 11
    4f319c835fd14ac94a826a1385a7183bef4b722c7f60df4d8afa33bafd55409c
    the level at rest; seed 12
    55be83df2bc6140102247a54d3c84d3ee617354eec1c9d37ea384e56732985b2
    after the review; seed 13, and the version here
    059d26856e5ddcba967ceb549759b519813634d021a39130ce91d70a88863994

    git log --reverse --format=%h mockingbird/identify.py
    git show <commit>:mockingbird/identify.py | sha256sum

The history does not prove the order in time. The commits were made by a
script from the saved files, the first three within the same second, so git
shows what each version was and not when it was fixed. That the first one
was fixed before the recordings were opened rests on the notes Claude kept
while it worked, which are not in the repository.

Seeds 1 to 9 were used while the tool was written, 11 before the second and
third version, 12 after the third. The reviewer of this pull request ran
seed 77 on the third version. The fourth was made with all of those in
view, so its fresh seed is 13, which no version had been run on. To see the
tables again:

    python -m mockingbird.lines 12 200 known
    python -m mockingbird.lines 12 1000 nothing
    python -m mockingbird.lines 12 200 known frame=1500
    python -m pytest tests/test_identify.py tests/test_identify_names.py
    python -m pytest tests/test_identify_recordings.py
    cd test && make COCOTB_TEST_MODULES=test_identify_chip
