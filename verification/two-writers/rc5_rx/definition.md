Written by Claude from the documents named below; see ../README.md. From the
next line on the file is as the second writer got it.

PHILIPS RC-5

METHOD NOTE: text was read through a small reading model; figures were seen only as extracted label text. The web-fetch budget ran out before further copies could be read.

SOURCES READ
[P1] PRIMARY. Philips Semiconductors SAA3010 Infrared remote control transmitter RC-5, Product specification, File IC01, June 1989. https://static.chipdip.ru/lib/238/DOC000238159.pdf (read twice)
     Second copy, partial text: https://manualmachine.com/philips/saa3010/4308004-datasheet (read once)
[S1] SECONDARY (ST restating RC-5). ST AN2957 Rev 2, June 2010, Implementing an RC5 infrared transmitter using the IR timer modulator of the STM8L10x.
     https://www.st.com/resource/en/application_note/cd00229682-implementing-an-rc5-infrared-transmitter-using-the-ir-timer-modulator-of-the-stm8l10x-microcontroller-stmicroelectronics.pdf (read once)

POINTS
Carrier: 1/12 of the oscillator frequency [P1] functional description. A figure in kHz was not found in [P1]. [S1] "The RC5 carrier frequency is 36 kHz."
Oscillator: operational fOSC max 450 kHz (CL = 160 pF); free-running 10 to 120 kHz [P1] AC characteristics. 432 kHz was not found in the text.
Bit time: 1.778 ms typ. [P1] Fig. 5 caption, extracted as "1 bit-time = 3.28 x TOSC = 1.778 ms (typ.)". The "3.28" does not give 1.778 ms at these frequencies; the reader noted probable OCR loss of powers of two elsewhere in the document. [S1] bit 1778 us, half bit 889 us.
Bit time in carrier periods: not printed in the text read. Arithmetic on [S1]: 1778 us x 36 kHz = 64.
Biphase coding: [P1] "The code is transmitted using a biphase technique as illustrated by Fig.5." Fig. 5 shows logic 1 and logic 0, but the text does not say which half has the burst.
  [S1] (SECONDARY) "A low to high transition means that the bit is "1", a high to low transition means "0"." The reader gave no sentence in [S1] saying in words which half has the burst.
Frame layout: [P1] "Start part - 1.5 bits (2 x logic 1)", "Control part - 1 bit", "System part - 5 bits", "Command part - 6 bits". [S1] 14-bit word: 2 start bits + control bit, 5 address bits, 6 instruction bits.
Control (toggle) bit: [P1] "will be complemented after key release". [S1] "is toggled every time a button is pressed".
Bit order: MSB first, from the "MSB LSB" labels in [P1] Fig. 4.
Duty: CONFLICT INSIDE [P1], seen in both copies: pin table says MDATA "modulated with 1/12 the oscillator frequency at a 25% duty factor"; functional description says "with a 50% duty factor". [S1] "fixed at 25%", pulse 6.94 us.
Repetition period: [P1] Fig. 4 "repetition time = 4 x 16 bit-times" (64 bit times). [S1] "64 x 1.778 = 113.792 ms (exactly 113.788 ms)".
Debounce: 16 bit-times; "debounce time + scan time = 18 bit-times" [P1] Fig. 4.

NOT FOUND
- Which half of the bit has the burst, stated in a PRIMARY document (figure only in [P1]).
- Number of carrier pulses per burst half: in neither source.
- Extended RC-5 field bit (second start bit as inverted command bit 6): in neither source.
- Tolerances on bit time or carrier: in neither source.
- Carrier in kHz from a PRIMARY document.

FOUND BY SEARCH, NOT READ (budget ran out)
- Philips PCA8521 data sheet: https://www.pe2bz.philpem.me.uk/pdf%20on%20typenumber/O-R/PCA8521_5.pdf
- Philips data sheet copies: https://datasheet.eeworld.com.cn/view/611522.html and https://datasheet.eeworld.com.cn/view/611516.html
- Microchip AN1064 (by file name): https://www.electro-tech-online.com/custompdfs/2007/04/01064A-4.pdf
- Microchip RC5 page: https://onlinedocs.microchip.com/oxy/GUID-4F03E8DA-A460-4C56-9CBC-7A84D8F28F77-en-US-2/GUID-E60D9063-7113-4199-92ED-EFBB5D63CCCF.html
