Written by Claude from the first program's header; see ../README.md. From the
next line on the file is as the second writer got it.

# Sheet: PS/2, host to device

- Program for one engine. Core clock 50 MHz. The chip is the PS/2 host (the
  computer's side); a keyboard or mouse is on the wires.
- Pins: `CLK` is pad 8 (uio[0]) and `DAT` is pad 9 (uio[1]). Both wires are
  open drain with pull-ups: the program writes level 0 to the pad and pulls
  the wire low with the direction bit; it never drives a wire high. Reading
  inputs 8 and 9 gives the wires' levels.
- For the host: push the byte to send. The program sends it to the device,
  with the parity bit worked out in the program (the host pushes the data
  byte and nothing else), and pushes one byte back: 0x00 when the device
  acknowledged, 0x01 when it did not. The host pops one result for each byte
  it sent.
- After a CLR both wires are let go.
- What the program does with no device, or with one that stops clocking, is
  not fixed here: choose, and say what you chose.
- State each time on the wires against the definition, and the range of
  device clocks the program works with.
