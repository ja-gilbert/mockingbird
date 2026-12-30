Written by Claude from the first program's header; see ../README.md. From the
next line on the file is as the second writer got it.

# Sheet: UART receiver with a parity check

- Program for one engine. Core clock 50 MHz.
- Pin: `RX` is input 1 (ui_in[1]). The line rests high.
- Line: 8E1, that is one start bit, eight data bits, one even parity bit, one
  stop bit, at 115200 baud. Choose ticks per bit and CLKDIV yourself.
- For the host: a good frame pushes one byte, the data byte, with the first
  data bit on the line in bit 0. A frame with the wrong parity bit, or with a
  stop bit of 0, pushes nothing, and the host is not told. Frames may follow
  each other with no pause.
- A byte that finds the RX FIFO full is dropped and RX_OVF is set (PUSH
  NOBLOCK); the program does not wait for the host.
- The program drives no pad.
- What the program does after a bad frame, and with a line that stays low, is
  not fixed here: take it from the definition and say what you chose.
- Measure and state the slowest and the fastest sender it reads, with frames
  back to back.
