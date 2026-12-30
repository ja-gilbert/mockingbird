Written by Claude from the documents named below; see ../README.md. From the
next line on the file is as the second writer got it.

I2C-BUS SPECIFICATION AND USER MANUAL, NXP UM10204, Rev. 7.0, 1 October 2021

METHOD NOTE: read 2026-12-29 through a small reading model from
https://www.NXP.com/docs/en/user-guide/UM10204.pdf in three passes. The
reader gave a paraphrase, with short quotes, not a word-for-word copy. The
table of times is as the reader listed it.

3.1.1 SDA and SCL signals. Both lines are bidirectional and tied to a
positive supply through pull-up resistors or current sources. When the bus is
free, both are HIGH. Outputs use open-drain or open-collector stages to allow
the wired-AND function.

3.1.2 Logic levels. VIL is 0.3 VDD and VIH is 0.7 VDD.

3.1.3 Data validity. SDA must be stable while SCL is HIGH. SDA may change
only while SCL is LOW. One clock pulse is generated per bit.

3.1.4 START and STOP. A START is SDA falling while SCL is HIGH. A STOP is SDA
rising while SCL is HIGH. Only the controller generates these. A repeated
START (Sr) keeps the bus busy and works the same way as a START.

3.1.5 Byte format. Each byte is 8 bits, sent MSB first, and each byte is
followed by an acknowledge bit. A target that is not ready can hold SCL LOW
to pause the controller.

3.1.6 ACK and NACK. The receiver pulls SDA LOW during the ninth clock to
acknowledge. SDA staying HIGH is a NACK. The document lists five situations
that cause a NACK, including no device at the addressed address and a
controller-receiver ending a transfer.

3.1.7 Clock synchronization. SCL is a wired-AND line. A controller that pulls
SCL low starts timing its low period and keeps the line low until its own
clock goes high. If another device still holds the line low, the line stays
low.

3.1.9 Clock stretching. A target can hold SCL LOW to slow the controller.
This is optional.

3.1.10 Target address and R/W bit. After START, a 7-bit address is sent
followed by the R/W bit (0 = write, 1 = read). The formats are:
- Controller-transmitter to target-receiver, with no change in direction.
- Controller reads right after the first byte. The controller sends a NACK
  before the STOP.
- Combined format: a repeated START and address with R/W reversed. The
  controller sends a NACK before the repeated START if it was receiving.
Note 4 of the transfer-format notes: I2C-bus compatible devices must reset
their bus logic when they receive a START or repeated START, so that they all
expect a target address next, even if the START is not in the proper format.

5.1 Fast-mode inputs include spike suppression and a Schmitt trigger on SDA
and SCL. tSP, the width of spikes that must be suppressed, is 0 to 50 ns for
Fast-mode (Table 10). The chip's inputs have no such filter; that is a limit
of the chip and not your program's business.

TABLE 11, characteristics of the SDA and SCL bus lines (min / max)

| Symbol (unit) | Standard-mode | Fast-mode |
|---|---|---|
| fSCL (kHz) | 0 / 100 | 0 / 400 |
| tHD;STA (us) | 4.0 / - | 0.6 / - |
| tLOW (us) | 4.7 / - | 1.3 / - |
| tHIGH (us) | 4.0 / - | 0.6 / - |
| tSU;STA (us) | 4.7 / - | 0.6 / - |
| tHD;DAT (us), I2C-bus devices | 0 / 3.45 | 0 / 0.9 |
| tSU;DAT (ns) | 250 / - | 100 / - |
| tr (ns) | - / 1000 | 20 / 300 |
| tf (ns) | - / 300 | 20 x (VDD / 5.5 V) / 300 |
| tSU;STO (us) | 4.0 / - | 0.6 / - |
| tBUF (us) | 4.7 / - | 1.3 / - |
| tVD;DAT (us) | - / 3.45 | - / 0.9 |
| tVD;ACK (us) | - / 3.45 | - / 0.9 |

Footnotes, as the reader gave them:
- tHD;DAT minimum 0: SCL must fall below 0.3 VDD before SDA enters the 0.3
  VDD to 0.7 VDD range, so a device holds SDA for a little after it sees SCL
  fall.
- The maxima of tHD;DAT, tVD;DAT and tVD;ACK apply only if the device does
  not stretch the LOW period. If the device stretches SCL, its data must be
  valid a set-up time before it releases the clock.
- A Fast-mode device in a Standard-mode system must still meet tSU;DAT of at
  least 250 ns. If it stretches SCL's LOW period, it must output the next bit
  tr(max) + tSU;DAT = 1250 ns before releasing the clock.
- tVD;DAT: the time from SCL LOW until the SDA output is valid.
