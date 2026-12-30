Written by Claude from the documents named below; see ../README.md. From the
next line on the file is as the second writer got it.

THE PS/2 MOUSE/KEYBOARD PROTOCOL

METHOD NOTE: read 2026-12-29 through a small reading model from
https://sys-sideshow.cs.tu-dortmund.de/lehre/ws22/bsb/aufgaben/2/ps2.html, a
university's copy, "slightly modified", of the page "The PS/2 Mouse/Keyboard
Protocol". The page names no author. There is no standard for PS/2 that could
be read in its place; this page is the description that is commonly used. The
numbered steps are quotes; the rest is the reader's report.

ELECTRICAL INTERFACE
- Data and Clock are open-collector lines, each with a pull-up resistor to
  Vcc (+5 V). A line is pulled low or left high-impedance.
- Pull-up value: 1 to 10 kOhm.
- Idle state: both lines high. This is the only state in which the device
  may begin transmitting.
- The device always generates the clock. The host can inhibit communication
  at any time by pulling Clock low.
- Bus states (Data, Clock): high, high: idle. high, low: communication
  inhibited. low, high: host request-to-send.

DEVICE-TO-HOST FRAME (11 bits)
- 1 start bit, always 0; 8 data bits, least significant bit first; 1 parity
  bit, odd parity; 1 stop bit, always 1.

HOST-TO-DEVICE FRAME
- The same 8 data bits (LSB first), 1 odd parity bit, and 1 stop bit,
  followed by a device-generated acknowledge bit. The page gives the frame as
  11 to 12 bits.
- The device acknowledges by pulling Data low and generating one last clock
  pulse (the 11th).

CLOCK
- Frequency: 10 to 16.7 kHz. High and low phases: each 30 to 50 us.

DEVICE-TO-HOST TIMING
- Data changes while Clock is high and is valid while Clock is low. The host
  reads on the falling edge.
- Rising clock edge to data transition: at least 5 us. Data transition to
  falling clock edge: at least 5 us and no more than 25 us.
- Host inhibit: Clock held low for at least 100 us.

HOST-TO-DEVICE COMMUNICATION
- The device generates the clock. The host sets request-to-send by pulling
  Clock low for at least 100 us, pulling Data low, then releasing Clock.
- The device checks for request-to-send at intervals no longer than 10 ms.
- Once it detects request-to-send, the device clocks in 8 data bits and 1
  stop bit. (So the reader reported it; the frame above also has the parity
  bit.)
- The host changes Data only while Clock is low. The device reads Data while
  Clock is high. This is the opposite of device-to-host.
- After the stop bit, the device acknowledges by pulling Data low and
  generating one more clock pulse. If the host does not release Data after
  the 11th pulse, the device keeps clocking until Data is released, then
  signals an error.
- The host can abort before the 11th pulse by holding Clock low for at least
  100 us.

The page's numbered host steps:
1. "Bring the Clock line low for at least 100 microseconds."
2. "Bring the Data line low."
3. "Release the Clock line."
4. "Wait for the device to bring the Clock line low."
5. "Set/reset the Data line to send the first data bit"
6. "Wait for the device to bring Clock high."
7. "Wait for the device to bring Clock low."
8. "Repeat steps 5-7 for the other seven data bits and the parity bit"
9. "Release the Data line."
10. "Wait for the device to bring Data low."
11. "Wait for the device to bring Clock low."
12. "Wait for the device to release Data and Clock"

Time limits for host-to-device:
- (a) The device must start generating clock within 15 ms after the host
  takes Clock low. If not, the host reports an error.
- (b) The whole packet must be sent within 2 ms. If not, the host reports an
  error.
- After the acknowledge the host may pull Clock low to inhibit communication
  while it processes data.
