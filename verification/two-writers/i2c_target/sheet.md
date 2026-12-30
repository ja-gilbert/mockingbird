Written by Claude from the first program's header; see ../README.md. From the
next line on the file is as the second writer got it.

# Sheet: I2C target (the device side)

- Program for one engine, at most 64 words in two pages of 32 (isa-v1.md).
  Core clock 50 MHz.
- Pins: `SDA` is pad 8 (uio[0]) and `SCL` is pad 9 (uio[1]). Open drain: the
  program writes level 0 to the pad and pulls the wire low with the direction
  bit; it never drives a wire high. Reading inputs 8 and 9 gives the wires.
- Address: 7 bits, 0x42. Buses of 100 kHz and 400 kHz.
- For the host: every transfer to this address puts its address byte in the
  RX FIFO: 0x84 for a write, 0x85 for a read. The bytes of a write follow it,
  each acknowledged. The bytes of a read are taken from the TX FIFO, one for
  each byte the controller clocks out, until the controller answers NACK.
- The target does not lose a data byte and does not invent one: it holds SCL
  low (clock stretching) while the RX FIFO is full, and before a byte of a
  read while the TX FIFO is empty.
- A transfer to another address is not acknowledged and gives the host
  nothing.
- A repeated START and a STOP are to be handled as the definition says. If
  there are places where your program does not see one, say exactly where.
- State the times of SDA against SCL at your CLKDIV, against the definition's
  limits for both bus speeds.
