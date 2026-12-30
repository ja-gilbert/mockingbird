Written by Claude from the first program's header; see ../README.md. From the
next line on the file is as the second writer got it.

# Sheet: RC-5 infrared receiver

- Program for one engine. Core clock 50 MHz.
- Pin: `RX` is input 1 (ui_in[1]): the output of an infrared receiver module.
  It is high at rest and low while the module sees a burst of the carrier.
  The program never sees the carrier itself. It drives no pad.
- For the host: two bytes for each whole frame of 14 bits, top bit first.
  Every bit is given inverted: a 1 of the frame is a 0 in the byte.
  First byte, bit 7 to bit 0: the two start bits, the toggle bit, the five
  address bits. Second byte: bits 7 and 6 are 1, bits 5 to 0 are the six
  command bits (inverted, like the rest).
  Example: start bits 1 1, toggle 0, address 5 (00101), command 53 (110101)
  gives 0x3A and then 0xCA.
- A held key repeats its frame; each repeat is two more bytes.
- A byte that finds the RX FIFO full is dropped and RX_OVF is set.
- What the host gets for a frame that breaks off, or for a burst of noise, is
  not fixed here: choose, and say what you chose. The program has to be ready
  for the next frame afterwards.
- Remote controls are not exact and modules make bursts a little longer or
  shorter than they were sent. Measure and state how fast and how slow a
  remote the program reads, and how much longer or shorter the bursts may be.
