Written by Claude from the documents named below; see ../README.md. From the
next line on the file is as the second writer got it.

CAN SPECIFICATION 2.0, PART A (Robert Bosch GmbH, September 1991)

METHOD NOTE: read 2026-12-29 through a small reading model from
https://acoustics.sabanciuniv.edu/ee308/doc/can2spec.pdf. The reader gave a
paraphrase, not a word-for-word copy; it says conditions, exceptions,
negations and numbers are kept. The last 2,574 characters of the text were
not read.

BUS VALUES
The bus has two complementary logical values, dominant and recessive. If both
are sent at once, the bus reads dominant. In a wired-AND bus, dominant is
logical 0 and recessive is logical 1. Electrical or optical levels are not
specified.

FRAME TYPES (3.1)
Four frame types exist: DATA, REMOTE, ERROR and OVERLOAD. Data and remote
frames are separated from preceding frames by an interframe space.

DATA FRAME (3.1.1), seven fields, in order
- Start of Frame: one dominant bit. A station may start only when the bus is
  idle.
- Arbitration Field: an 11-bit identifier plus the RTR bit. The RTR bit is
  dominant in data frames and recessive in remote frames. The seven most
  significant identifier bits must not all be recessive.
- Control Field: six bits, containing the data length code (0 to 8 bytes) and
  two reserved bits. Reserved bits are sent dominant, but receivers accept
  any combination.
- Data Field: 0 to 8 bytes, sent most significant bit first. It may be empty.
- CRC Field: a 15-bit CRC sequence, computed with the stated generator
  polynomial, followed by one recessive CRC delimiter bit.
- ACK Field: the transmitter sends two recessive bits. Receivers that got a
  correct message send a dominant ACK slot. The ACK delimiter is recessive.
- End of Frame: seven recessive bits.

INTERFRAME SPACING (3.1.5)
- Intermission: three recessive bits. No station may start a data or remote
  frame during it. The only action allowed is signalling an overload.
- Bus Idle: any length. A pending message starts in the first bit after
  intermission. A dominant bit detected during bus idle is read as Start of
  Frame.
- Suspend Transmission: an error-passive transmitter sends eight extra
  recessive bits after its message. If another station starts transmitting,
  this station becomes a receiver.

CODING (section 5)
Start of Frame, arbitration, control, data and CRC sequence are bit-stuffed.
After five consecutive identical bits, the transmitter inserts a
complementary bit. CRC delimiter, ACK field and end of frame are fixed-form
and not stuffed. The code is NRZ.

BIT TIMING (section 8)
- Hard synchronization: occurs on a recessive-to-dominant edge during bus
  idle. The bit time restarts with SYNC_SEG, so the edge falls inside it.
- Resynchronization jump width: programmable from 1 to min(4, PHASE_SEG1).
- Resynchronization: if the phase error is within the jump width, the effect
  matches hard synchronization. If the error is larger and positive,
  PHASE_SEG1 is lengthened by the jump width. If it is larger and negative,
  PHASE_SEG2 is shortened by the jump width.
- Synchronization rules:
  1. Only one synchronization per bit time.
  2. An edge is used only if the previous sample differs from the bus value
     right after the edge.
  3. Hard synchronization happens on recessive-to-dominant edges during bus
     idle.
  4. Other recessive-to-dominant edges resynchronize. A transmitting node
     does not resynchronize on a recessive-to-dominant edge with positive
     phase error when only those edges are used.

NOT READ
- The division of the bit time into segments in time quanta and where the
  sample point lies; error and overload frames in detail; the oscillator
  tolerance figure.
