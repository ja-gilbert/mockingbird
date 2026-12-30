Written by Claude from the first program's header; see ../README.md. From the
next line on the file is as the second writer got it.

# Sheet: CAN listener

- Program for one engine. Core clock 50 MHz.
- Pin: `RX` is input 1 (ui_in[1]): the receive output of a CAN transceiver,
  1 for recessive, 0 for dominant. The program drives no pad: it does not
  acknowledge and sends nothing.
- Bit rate: 1 Mbit/s, 50 clocks a bit. Choose ticks per bit and CLKDIV. The
  same words should also work at 500 and 250 kbit/s with CLKDIV doubled.
- For the host: the bits of the bus as they are, stuff bits and all, eight to
  a byte, the first in bit 7, beginning with the start-of-frame bit. Each
  full byte is pushed. When eight recessive bits in a row have come the frame
  is over: the program pushes 0xFF once to mark the end, does not push the
  bits that did not fill a byte, and waits for the next start of frame. The
  host removes the stuff bits and checks the CRC.
- Started (or cleared) in the middle of a frame, the program must not give
  the host a piece of that frame.
- A byte that finds the RX FIFO full is dropped and RX_OVF is set.
- Senders are not exact. The program has to stay in step the way the
  definition says a node does. Measure and state the slowest and the fastest
  sender it reads, with frames that have long runs of equal bits.
