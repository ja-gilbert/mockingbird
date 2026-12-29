# Five protocols to pick from

None of these is in `programs/`. Each has a public definition, a task of
about an evening, and a definition of "works" in numbers that you can read
off the output of `python -m mockingbird.run`. They are in order of how hard
I expect them to be, which is a guess.

The same three things hold for all five.

- **The host hands over message bytes and no more.** The bytes of `--push`
  are the message. The timing, the framing and the levels on the line are
  the program's job. If your design has the host do more than that, for
  example work out a parity bit or a checksum, that is allowed: say so in
  the form.
- **The numbers under "Works" are the test.** When I get your program I run
  it with the commands you give me and compare the output with them. Where a
  number is not from the linked document, the text says so.
- **Some lines are marked (message).** They say which parts and bits have to
  be on the pin, and in what order. The other lines, and the times inside a
  message line, are times and limits. [How the result is recorded](record.md)
  uses the difference: a program whose message is right and whose times are
  off works in part.
- **The other direction is a second result.** Each task is a sender. If you
  have time left and want more, write the receiver: the input comes from
  `--drive`, and the bytes your program PUSHes show with `--pop`.

The clock is 50 MHz, so a clock is 20 ns. A tick is CLKDIV clocks, and one
instruction takes one tick plus its delay.

"Your pad" below is any of the bidirectional pads, pins 8 to 15: `--pullup`
wants its number or name, as in `--pullup 8`. A run lists the first 60
levels of a pin; `--all` lists every one. A program that never comes to rest
runs for 20 ms unless you give `--time`.

## 1. IrDA SIR, sending bytes

Infrared serial links as in old laptops and phones. A byte is a UART frame,
but a 0 bit is a short pulse of light and a 1 bit is nothing.

- **Definition:** Vishay, "IrDA, Physical Layer", document 82513,
  <https://www.vishay.com/docs/82513/physicallayer.pdf>: the figure of a
  UART frame beside its IR frame, and Table 2.
- **Task:** send the pushed bytes at 115.2 kbit/s on an output pin, which is
  high while the LED is on.
- **Works,** with `--push 0x55,0x0f`:
  - the pin is low when nothing is sent;
  - each byte is ten bit times: a start bit (0), eight data bits with the
    least significant first, a stop bit (1) **(message)**;
  - every 0 is one pulse and every 1 is none, so 0x55 gives five pulses, two
    bit times apart, and 0x0f gives a pulse for the start bit and four more
    in bit times 5 to 8 **(message)**;
  - a pulse lasts 1.41 to 2.23 us (Table 2; nominal 1.63 us, 3/16 of a bit);
  - a bit time is 8.61 to 8.75 us, which is 115.2 kbit/s within the 0.87 %
    of Table 2. It is measured inside one byte: the time from the start of
    one pulse to the start of another, divided by the number of bit times
    between the two. In 0x55 successive pulses are two bit times apart.

## 2. Apple Desktop Bus, sending a command

The keyboard and mouse bus of Macintosh computers before USB: one wire, open
collector, pulled up to 5 V.

- **Definition:** Microchip, application note AN591, "Apple Desktop Bus",
  <https://www.microchip.com/en-us/application-notes/an591>, the list "ADB
  Elements" and the description of a command. The PDF itself:
  <https://ww1.microchip.com/downloads/aemDocuments/documents/MCU08/ApplicationNotes/ApplicationNotes/00591b.pdf>,
  and a copy:
  <https://bitsavers.mirrorservice.org/components/microchipTechnology/_appNotes/AN591B_ADB.pdf>.
- **Task:** as the host computer, send one command byte: the Attention
  signal, the Sync signal, eight bits, the stop bit.
- **Works,** with `--push 0x2c` (the note's example, "Device 2, Talk
  Register 0") and a pull-up on your pad:
  - Attention: low for 800 us **(message)**;
  - Sync: high for 70 us **(message)**;
  - eight bit cells of 100 us, most significant bit first: a 0 is low for
    65 us and high for 35 us, a 1 is low for 35 us and high for 65 us
    **(message)**;
  - the stop bit: low for 65 us, then the line is let go **(message)**;
  - every one of these times within 3 %, the tolerance the note gives for a
    host;
  - a second run, the same command without `--pullup`: wherever the line
    was high the output now shows `z`. The bus is open collector, so the
    chip may pull the line low and may never drive it high.
- **Not tested:** what follows the stop bit. Each pushed byte is one
  command of its own.

## 3. HDQ, writing a register

Texas Instruments' one-wire interface to battery fuel gauges.

- **Definition:** Texas Instruments, application report SLUA408A, "HDQ
  Communication Basics", <https://www.ti.com/lit/pdf/slua408>. The limits of
  a bit below are from the data sheet of one of the parts it covers, the
  bq2019 (SLUS465E), <https://www.ti.com/lit/gpn/bq2019>.
- **Task:** send a break, then a command byte and a data byte, as a host
  that writes one register.
- **Works,** with `--push 0x82,0x55` (a write to register address 2, then
  the data 0x55) and a pull-up on your pad:
  - the break: low for 190 us or more, then high for 40 us or more
    **(message)**;
  - sixteen bits, each beginning with a falling edge, the least significant
    bit of each byte first **(message)**;
  - a 1 is low for 32 to 50 us, a 0 is low for 100 to 145 us;
  - from one falling edge to the next: 190 us or more;
  - a second run, the same command without `--pullup`: every high shows
    as `z`. The line is open drain.
- **More, if you want it:** read a register. After a command byte with its
  top bit 0 the part answers within 190 to 320 us with eight bits of its
  own, a 1 low for 32 to 50 us and a 0 low for 80 to 145 us, in a bit of 190
  to 250 us. Put such an answer on the pad with `--drive` and PUSH the byte.

## 4. SDI-12, a break and a command

The bus of weather and water sensors: 1200 baud on one wire, with a break
that wakes the sensors up.

- **Definition:** SDI-12 Support Group, "SDI-12, A Serial-Digital Interface
  Standard for Microprocessor-Based Sensors", version 1.4,
  <https://sdi-12.org/specification.php?file_id=1>, sections 3.1, 4 and 7.
- **Task:** as the data recorder, send a break, the marking after it, and
  the pushed characters. The logic is negative: marking, a 1, is the low
  voltage and spacing, a 0, is the high one. Take pin high as the high
  voltage on the line.
- **Works,** with `--push 0x30,0x21`, the command `0!` (is sensor 0 there?),
  and `--time 45ms`:
  - the line is low while nothing is sent;
  - the break: high for 12 ms or more **(message)**;
  - then low for 8.33 ms or more **(message)**;
  - then the two characters, each ten bits: a start bit (high), seven data
    bits with the least significant first and each inverted (a 1 is low),
    an even parity bit, inverted like the data, and a stop bit (low). Both
    characters happen to have a parity bit of 0. Whether the host or the
    program works the parity out is up to you **(message)**;
  - a bit is 833.3 us, within 1 %. The 1 % is mine: the standard states no
    tolerance specifically for a bit. Its section 7.0 gives 0.40 ms for
    all its timing, and section 3.0 a general 10 % for values without
    limits of their own;
  - no more than 1.66 ms of low between the stop bit of one character and
    the start bit of the next.
- **Not tested:** letting go of the line. The standard has the recorder give
  up the line within 7.5 ms after the stop bit of the last character, so
  that the sensor can answer. Here the program may drive the line all the
  time.

## 5. DCC, sending a packet to a model railway

Digital Command Control: the track voltage itself is the signal, and every
bit is one full cycle of a square wave, short for a 1 and long for a 0.

- **Definition:** National Model Railroad Association, S-9.1, "Electrical
  Standards for Digital Command Control", section 2 and Table 2.1 of the
  draft of June 16, 2026, which is what the NMRA has on its site,
  <https://www.nmra.com/sites/default/files/standards/sandrp/DCC/S/s-9.1_electrical_standards_for_digital_command_control.pdf>,
  and S-9.2, "Communications Standards for Digital Command Control", of
  July 2004, the general packet format and the idle packet,
  <https://www.nmra.com/sites/default/files/standards/sandrp/DCC/S/s-92-2004-07.pdf>.
  An older edition of both as web pages:
  <https://nmra-ja.readthedocs.io/en/latest/S-9.1-electrical-standards.html>
  and
  <https://nmra-ja.readthedocs.io/en/latest/S-9.2-dcc-communications-standard.html>.
- **Task:** as the command station, send packets whose bytes the host
  pushes: the preamble, the 0 before each byte, the bytes, the 1 at the end.
  The host works out the error detection byte. How the host tells the
  program where a packet ends is yours to design.
- **Works,** with the three bytes 0xff, 0x00, 0xff of the idle packet, and
  `--time` and `--all` so that the whole packet is listed:
  - a preamble of 14 or more 1 bits **(message)**;
  - then 0, 11111111, 0, 00000000, 0, 11111111, 1: each byte most
    significant bit first **(message)**;
  - a 1 bit: high for 58 us and low for 58 us, each half 55 to 61 us and
    the two halves no more than 3 us apart;
  - a 0 bit: each half 95 to 123 us, nominally 100 us, and the two halves
    no more than 3 us apart. These are the draft's limits for a 0 that is
    not stretched; the older edition allows a half of up to 9900 us.
- **Not tested:** what the line does between packets, and what happens when
  the host is late with a byte. Say in the form what your program does.
- **Why it is last:** the two kinds of bit differ in length in both halves,
  and the chip has no instruction that jumps on a data bit. Finding a way
  round that is the task. If you find none, say how far you got.
