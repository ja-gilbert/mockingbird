; Centronics printer port: sends bytes to a parallel printer, or to any
; part that takes eight data lines and a strobe. Written by Claude; see
; docs/ai-use.md.
;
; Ten outputs and one input: D0 to D7 on the bidirectional pads 8 to 15,
; STROBE, low to say that a byte is there, and BUSY from the printer,
; high while it cannot take one. The host pushes the bytes and pops
; nothing; the TX-empty bit says that the last byte was taken off the
; FIFO.
;
; For every byte the program waits until it sees BUSY low, puts the byte
; on the eight lines in one clock, 2 ticks later pulls STROBE low for 2
; ticks, and leaves the lines as they are for 5 ticks more and until the
; next byte. With CLKDIV 50 a tick is 1 us: the lines are still for 2 us
; before STROBE falls and for 5 us after it rises, and STROBE is low for 2
; us, where printers ask for 0.5 us and the later IEEE 1284 for 0.75 us of
; each. A byte takes 9 us if the printer is never busy.
;
; BUSY is looked at 6 ticks after STROBE fell, and an input is seen 2
; clocks late: a printer has to raise it within 5.94 us, or the next byte
; follows; IEEE 1284 gives a printer 0.5 us. The line ACK is not used.
;
; The pads are made outputs once, at the start. A clear in the middle of a
; strobe ends it one tick later, after 1 to 3 us in all, with the byte
; still on the lines. STROBE is low from the chip's reset until the
; program starts.
.pin D0 8                  ; D0 to D7: the pads 8 to 15
.pin STROBE 0
.pin BUSY 0                ; an input
.cfg SHIFT 3               ; the low bit first: bit 0 on D0
.cfg JMPPIN 0
.cfg CLKDIV 50

init:  SETP PIN STROBE, 1
       MOV  OSR, ~NULL
       OUT  DIR D0, 8          ; the eight pads drive
next:  PULL                    ; tick 7 of the byte before
wait:  JMP  PIN, wait          ; tick 8: BUSY is high
       OUT  PIN D0, 8 [1]      ; ticks 0 and 1: the byte
       SETP PIN STROBE, 0 [1]  ; ticks 2 and 3
       SETP PIN STROBE, 1 [1]  ; ticks 4 and 5
       JMP  next               ; tick 6
