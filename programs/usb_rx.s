; Low-speed USB listener: gives the host the level of D+ in every bit time of
; every packet on the two lines, and marks where each packet ends. It drives
; nothing, and first lets go of both lines if an earlier program drove them.
; Written by Claude; see docs/ai-use.md.
;
; What it does not do: undo the NRZI coding and the bit stuffing, or check a
; CRC. Those are the host's, and parse() and check() in mockingbird/usb.py do
; them. It answers nothing: see programs/usb_tx.s for why no program here is
; a USB device or host.
;
; For the host. Each byte popped holds the level of D+ in eight bit times, the
; first in bit 0: 1 is K, 0 is J. A packet's first byte begins with the first
; K of its SYNC. When both lines are low, the end of a packet, the program
; fills the byte it is in with 0s, pushes it and pushes a 0x00. No byte of a
; packet is 0x00, because no packet holds D+ for eight bit times, so a 0x00
; ends a packet; when the last byte had just been filled there are two. D+
; alone does not show which of the last levels were still bits: a packet is
; whole bytes, and parse() finds its end by that.
; A byte takes 264 clocks or more on the line and the host port pops one in
; 196. A full RX FIFO drops bytes and sets RX_OVF.
;
; A bit is 33 ticks, and CLKDIV is 1. The program syncs on every edge of D+,
; with looks 2 ticks apart: a loop of JMP PIN after a J and one of JMP !PIN
; after a K. 19 ticks after the look that saw an edge it reads both lines, to
; see the end of a packet, and 4 ticks later D+, about two thirds into the
; bit; with no edge it reads again every 33 ticks. Measured: it reads a
; sender whose bit is 32.0 to 34.5 clocks, 1.449 to 1.5625 Mbit/s. Low speed
; is 33.3 clocks, and the standard lets a sender be 1.5 % off: 32.8 to 33.8.
; Those are senders with every edge on time. With every second edge 75 ns
; early or late, what a device's receiver has to take, it reads 32.625 to
; 34.0 clocks, more than the standard's range. With 152 ns, what a hub's port
; has to take from a device, it reads 33.0 to 33.75 clocks and loses packets
; from a sender more than 1 % fast or 1.25 % slow. A packet read wrong there
; can have a right CRC.
;
; Start it with RUN and CLR together. CLR sets PC to word 0 and OSR to 0, and
; the first word lets go of the two lines with the 0s in OSR. With RUN alone
; an engine goes on where the program before it stood (docs/isa-v1.md, "PC and
; START"). If that was word 0, with 1s left in OSR, the first word drives the
; lines instead.
;
; After a start it waits until D+ has been low for 96 looks 3 ticks apart,
; more than 8 bit times, so a packet that is under way is left out. Both
; lines low with no packet before it, a keep-alive or a bus reset, pushes
; nothing.
.pin DP 8
.pin DM 9
.cfg SHIFT 2               ; IN to the right: the first level ends in bit 0
.cfg JMPPIN 8              ; JMP PIN looks at D+
.cfg CLKDIV 1

       OUT  DIR DP, 2          ; let go of both lines: OSR is 0 after CLR
begin: SET  X, 95 [1]
look:  JMP  PIN, begin         ; D+ is high: a packet. Count again
       JMP  X--, look [1]
       JMP  start
eop:   IN   NULL, 1            ; the end of a packet: fill the byte with 0s.
       JMP  Y--, eop           ; Y is one less than the bits that are missing
       PUSH NOBLOCK
       PUSH NOBLOCK            ; ISR is 0 after a PUSH: the 0x00
start: SET  Y, 8
       WAIT PIN DP, 1          ; the first K of a SYNC
edge:  NOP  [12]
pack:  JMP  Y--, more          ; tick 14 after the look that saw the edge
       PUSH NOBLOCK            ; eight levels are in
       SET  Y, 7
samp:  MOV  OSR, ISR           ; tick 17: the levels wait in OSR
       MOV  ISR, NULL
       IN   PIN DP, 2          ; tick 19: both lines
       MOV  X, ISR
       MOV  ISR, OSR
       JMP  !X, eop            ; both low
       IN   PIN DP, 1          ; tick 23: the level of this bit
       JMP  PIN, high
       SET  X, 9               ; D+ is low: ten looks for a rise
plo:   JMP  PIN, edge
       JMP  X--, plo
       JMP  pack               ; none: the next bit, 33 ticks after this one
more:  JMP  samp [1]
high:  SET  X, 9               ; D+ is high: ten looks for a fall
phi:   JMP  !PIN, edge
       JMP  X--, phi
       JMP  pack
