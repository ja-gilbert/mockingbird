Written by Claude from the documents named below; see ../README.md. From the
next line on the file is as the second writer got it.

USB POWER DELIVERY, BMC PHYSICAL LAYER

METHOD NOTE: NO chapter 5 body text of the USB PD standard was read. Copies of the standard were cut inside the front matter. Every value below comes from PHY makers' data sheets that restate the standard, read once each through a small reading model.

SOURCES READ
[T1] SECONDARY for the standard (TI's own data sheet). TI TUSB422 data sheet, timing requirements, "CC pins in PD mode". https://www.ti.com/document-viewer/TUSB422/datasheet/timing-requirements-a-1475067680-timingreq.html
[T2] SECONDARY for the standard (TI's own data sheet). TI TPS65988, SLVSDB5B, July 2018 - August 2021, sec. 6.9 USB-PD baseband signal characteristics. https://ti.com/document-viewer/lit/html/SLVSDB5B/GUID-23CDE6D0-5758-49DF-9055-37B8AFA30CC8
[T3] SECONDARY for the standard (TI's own data sheet). TI TPS25741/TPS25741A, SLVSDJ5D, section on BMC transmission. https://ti.com/document-viewer/TPS25741A/datasheet/usb-power-delivery-bmc-transmission-cc1-cc2-vtx-slvsdg87724
[F1] SECONDARY for the standard (onsemi's own data sheet). FUSB302 Rev. 2, p. 13 of 35. https://www.alldatasheet.com/html-pdf/1082786/ONSEMI/FUSB302MPX./3399/13/FUSB302MPX..html
     The reader warned that the min/typ/max columns were unclear in the extracted text.

THE STANDARD: OPENED, BUT CHAPTER 5 BODY NOT REACHED
- USB PD Rev. 2.0 V1.0, 11 August 2014: https://xdevs.com/doc/Standards/USB%203.1/usb_31_030215/USB%20Power%20Delivery/USB_PD_R2_0%20V1.0%20-%2020140807.pdf (text read ends in the List of Figures; whole text limited to 120,000 characters)
- IS/IEC 62680-1-2:2022 (USB PD Rev. 3.1 V1.1): https://services.bis.gov.in/tmp/LITD22720499_09122022_1.pdf (ends in the table of contents; it lists 5.3 Symbol Encoding p. 86, 5.6.1.1 Preamble p. 89, 5.8 BMC p. 95)
- USB PD Rev. 3.0 V1.1 on community.infineon.com: returned only "[binary data]"

POINTS
fBitRate: min 270, nominal 300, max 330 kbps [T1], [T2].
tUnitInterval: min 3.03, max 3.7 us [T1], [T2]; [F1] 3.03 and 3.70. Nominal 3.3 [T1], 3.33 [T2].
BMC coding rule: [T3] "There is always an edge at the end of each bit or unit interval, and ones have an edge half way through the unit interval."
tHoldLowBMC: SOURCES DIFFER. [T1] min 1 us, max 23 us. [F1] reader put 1 us in the MAX column, columns uncertain. Not resolved. [F1] describes it (paraphrase) as the time to stop driving the line after the final high-to-low transition.
tEndDriveBMC: max 23 us [T1], [F1]. [F1] paraphrase: time to stop driving the line after the frame's last bit.
tStartDrive: min -1, max 1 us [T1], [F1]. [F1] paraphrase: before the preamble's first bit.
Gap between frames: [T1] prints "tInterFrameCap" (as read) min 25 us, max 50 us. That this is tInterFrameGap is the reader's suggestion.
nTransitionCount: 3. [T1], [T2] minimum to detect a non-idle bus; [F1] 3 edges.
tTransitionWindow: min 12, max 20 us [T2] (as a detection time window); [F1] "12 us min to 20 us max window".
tRxFilter: min 100 ns [T1], [T2]; [F1] 100 ns read in the typ column.
Rise and fall time: min 300 ns [T2]. [F1] reader put 300 ns in the max column (columns uncertain).
High level: 1.05 to 1.2 V, 1.125 typ [T2]; [F1] 1.05 to 1.20 V. Low level: 0 to 75 mV [F1].

NOT FOUND
- Preamble: number of bits, pattern, first bit, last bit.
- Bit order within bytes.
- 4b5b symbol table and K-codes.
- SOP ordered set; EOP; CRC.
- The rule about the final edge and the trailing level at the end of a packet (only the parameter descriptions in [F1]).
- Line idle level.
- pBitRate (allowed drift within a packet).
- tTransmit and tReceive (GoodCRC timing).
- Any value directly from the standard.

FOUND BY SEARCH, NOT READ (budget ran out)
- USB PD R3.2 V1.1 chapter 5 compare report: https://www.scribd.com/document/982157882/Compare-Report-USB-PD-R3-2-V1-1-2024-10-Chapter-5-PHY-Layer
- USB PD R3.0 V1.1 copy: https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/138/USB_5F00_PD_5F00_R3_5F00_0-V1.1-20170112.pdf
- TI TPS65988 physical layer section: https://www.ti.com/document-viewer/lit/html/SLVSDB5B/GUID-C009E998-4B2D-4389-B900-60D9FF542BF9
- TI TPS65981 section: https://ti.com/document-viewer/lit/html/SLVSDC2C/GUID-218D4D49-2D79-4994-8AA2-BB00D6385ED2
- ST RM0438 UCPD chapter: https://stm32.dirba.io/rm0438-stm32l5/51-usb-type-c-usb-power-delivery-interface-ucpd/
- FUSB302B p. 16-18: https://www.omo-ic.com/pdf/606111/fusb302bucx-on-semiconductor/P16-P18.html
