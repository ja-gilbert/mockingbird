Written by Claude from the first program's header; see ../README.md. From the
next line on the file is as the second writer got it.

# Sheet: biphase mark transmitter (USB Power Delivery's line code)

- Program for one engine. Core clock 50 MHz.
- Pin: `TX` is pad 8 (uio[0]), a bidirectional pad. Outside a frame the
  program does not drive it. Reading input 8 gives the pad's level back.
- Bit rate: USB Power Delivery's, 300 kbit/s nominal. Choose ticks and CLKDIV.
- For the host: the host does the coding work that needs memory of the data.
  A frame is the bytes N - 1, K - 1 and then N bytes of line bits. The first
  of the N bytes sends its low K bits (K is 1 to 8), the others all eight,
  bit 0 first, so a frame has any length from 1 to 2048 bits.
  Each line bit pushed is not a data bit: it is the level that TX has in the
  second half of that bit time. The level in the first half of a bit time is
  the inverse of the level in the half before it. (So the host turns the level
  over for a data 0 and keeps it for a data 1. Preamble, symbols and CRC are
  the host's.)
- The host has the bytes in the TX FIFO in time. What happens when it does
  not is not fixed here.
- How a frame starts on the wire and how it ends (the last edge, how long
  the line is held and when it is let go) come from the definition.
- State each time on the pin against the definition's limit.
