Written by Claude from the documents named below; see ../README.md. From the
next line on the file is as the second writer got it.

UART 16550 - what was actually read (read 2026-12-28)
All text came through a reading model; quotes are as it returned them.

SOURCES
[U1] National Semiconductor PC16550D data sheet, June 1995 (TL/C/8652). PRIMARY.
     https://pdos.csail.mit.edu/6.828/2018/readings/hardware/PC16550D.pdf (read twice)
[U2] TI TL16C550C data sheet, SLLS177I, Rev I, March 2021. PRIMARY. https://ti.com/lit/gpn/tl16c550c (reader paraphrased, gave no quotes)
[U3] Exar ST16C550 data sheet, Rev 5.01, April 2005. PRIMARY. https://www.maxlinear.com/ds/st16c550_501_040605.pdf
[U4] Exar XR16L2550 data sheet, Rev 1.1.3, September 2010. PRIMARY. https://www.maxlinear.com/ds/xr16l2550_113_083110.pdf

FRAME FORMAT AND BIT ORDER
- "Bit 0 is the least significant bit. It is the first bit serially transmitted or received." [U1 Table II note 1 p.14]; same [U2 7.7.1]
- 5, 6, 7 or 8 data bits [U1 8.1 p.15; U2 7.7.7]
- Stop bits: LCR bit 2 = 0: one. Bit 2 = 1: 1.5 for 5-bit words, 2 for 6-8 bit words. [U2 Table 7-7]
- The receiver "checks the first Stop bit only." [U1 8.1 p.15]; same [U2]
- Parity bit sits "between the last data word bit and Stop bit of the serial data" [U1 8.1 LCR bit 3]

SAMPLING
- Receiver clock is 16x the baud rate (RCLK) [U1 6.0 p.12; U2; U3]
- Start bit: counting starts on the falling edge at 16x; "After 7 1/2 clocks the start bit time should be shifted to the center of the start bit." [U3]
- "After 8 clocks the start bit period should be at the center of the start bit." [U4 2.12]
- Data and stop bits: "The rest of the data bits and stop bits are sampled and validated in this same manner to prevent false framing." (mid-bit) [U4 2.12]
- NOTE: U3 says 7 1/2 clocks, U4 says 8.

FALSE START
- If still logic 0 at the centre, the start bit is validated; "Evaluating the start bit in this manner prevents the receiver from assembling a false character." [U3]; same check [U4]
- U1 and U2 list false start bit detection as a feature only.

PARITY
- Even: "an even number of logic 1s is transmitted or checked" (LCR bits 3 = 1, 4 = 1) [U1 8.1]
- Odd: "When bit 3 is a logic 1 and bit 4 is a logic 0, an odd number of logic 1s is transmitted or checked." [U1 8.1 p.15]
- The count covers data bits and parity bit together. [U2 7.7.7, paraphrase]
- Stick parity (LCR bit 5): with bits 3, 4, 5 set the parity bit is 0; with bits 3, 5 set and 4 clear it is 1. [U2 7.7.7]

FRAMING ERROR
- "Bit 3 is set to a logic 1 whenever the Stop bit following the last data bit or parity bit is detected as a logic 0 bit." [U1 8.4 p.16]
- "The UART will try to resynchronize after a framing error."; it assumes the error was due to the next start bit [U2], "it samples this 'start' bit twice and then takes in the 'data'" [U1 8.4]

BREAK
- Input held at logic 0 "longer than a full word transmission time" [U1 8.4 bit 4]; that time = start + data + parity + stop bits [U2 7.7.8]
- "only one zero character is loaded into the FIFO" [U1 8.4]
- Next character is enabled only after SIN has been marking for at least two RCLK samples and then a valid start bit arrives. [U2 7.7.8, paraphrase]

BYTE RECEIVED WITH AN ERROR
- Kept with a flag: "In the FIFO mode this error is associated with the particular character in the FIFO it applies to."; "This error is revealed to the CPU when its associated character is at the top of the FIFO." [U1 8.4 p.16]; same [U2 7.7.8]; error tags per FIFO byte [U4 2.12]
- "The receive character does not have correct parity information and is suspect." [U3]
- None of the texts read says that a byte with a parity or framing error is dropped.

NOT FOUND
- In U1 and U2: the sample position within a bit and the false-start mechanism (found only in U3 and U4).
