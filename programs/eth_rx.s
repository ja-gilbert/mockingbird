; 10 Mbit Ethernet receiver, 10BASE-T, for a chip that is clocked at 60 MHz.
; Written by Claude; see docs/ai-use.md.
;
; A bit is 6 clocks of 60 MHz. The chip is constrained and signed off at 50
; MHz. With a clock of 60 MHz the chip tests pass on the RTL and at gate level
; without delays (GitHub run 53060806218), which says nothing about speed.
; Nothing has run at 60 MHz on a board. Note 13 of docs/flexibility-probe.md
; says more.
;
; The level after the edge in the middle of a bit is the bit. The program
; times every byte from that edge in its first bit. Counted from the clock at
; which it sees the edge, it reads the bits at clocks 1, 7 .. 43. At clock 46
; the line says whether the next byte begins with a rise or a fall, and the
; program looks for it at clocks 47, 48 and 49. Without one the frame is over.
; So edges may come 8.2 ns early or late if the sender's clock is within
; 0.03 % of the chip's, as two crystals are. A sender that is further off
; takes from the same margin: 6 ns are left at 0.5 %, 4 ns at 1 % and 0.3 ns
; at 2 %. All of these are measured. A receiver should take edges that are
; 13.5 ns off, so a long cable can be too much for this one.
;
; Before a frame the line has to be low for 18 clocks, 300 ns, so the program
; never begins inside one. Then 0 1 1 is the end of the start of frame
; delimiter for it; it does not ask for all eight bits. The first bits of the
; preamble may be missing, and the first one that comes may be wrong, as the
; data sheet of a transceiver, the ML4658, allows. A preamble with 0 1 1 in
; it can end too early. That frame, like one without a delimiter, gives no
; byte, or bytes whose check sequence is wrong. A link pulse does nothing.
;
; Engine 0 pushes the bytes of a frame, least significant bit first, from the
; destination address to the check sequence (FCS), which is the host's to
; check. A frame may end with up to 7 bits too many. They come as one more
; byte, so a host that finds the FCS wrong tries without the last byte. A
; frame of less than 64 bytes, which a receiver drops, comes like any other,
; and so does what is left of one that breaks off: to drop them is the
; host's. The other engines make the queue longer:
;
;   engine  START      LINK        part
;   0       start, 0   0           receives
;   1       fifo, 28   4 (from 0)  makes the queue longer
;   2       fifo, 28   5 (from 1)  the same
;   3       fifo, 28   6 (from 2)  the same; the host pops here
;
; So the chip sends nothing, and no link pulses. A port that hears none for
; 50 to 150 ms takes the link for down and sends no frames: this table is
; for a line that another port keeps up. The second table is a port.
;
; The line brings a byte in 48 clocks and the host port needs 196 to take
; one. A frame of up to 150 bytes gets through if the host pops from its
; first byte on with the port at its fastest, and one of up to 115 if it
; comes late. From a sender that is 2 % fast it is one byte less. A longer
; one loses bytes and sets RX_OVF in engine 0. The frame is over when a POP
; finds nothing. The program waits from the frame's end on, and hears the
; next frame only after the host has pushed one byte, whatever it is, to
; engine 0. That POP comes late, by 2.5 us for each byte of the frame,
; because the host is slower than the line. So the chip hears a frame that
; begins 168 us after the end of one of 64 bytes, or 380 us after one of 150,
; and loses one that begins earlier, where the gap between two frames may be
; 9.6 us. A host that pushes two bytes before a frame hears two frames 9.6 us
; apart, but no POP finds nothing between them: their bytes come in one
; piece, 157 at most, and only the content says where the first ends.
;
; With eth_tx.s in engines 1 to 3 the chip sends and receives, one at a time,
; and no program is loaded again:
;
;   engine  program   listening          sending
;   0       eth_rx.s  START 0,  LINK 0   START 28, LINK 0
;   1       eth_tx.s  START 40, LINK 4   the same
;   2       eth_tx.s  START 40, LINK 5   START 0,  LINK 5
;   3       eth_tx.s  START 48, LINK 0   START 32, LINK 6
;
; START counts from the next CLR, so the host writes the three START values
; of the other column at any time before a turn. The turn to sending is then
; CTRL = RUN and CLR for engines 0, 1 and 2, LINK of engine 3 and its CTRL,
; in this order, so that nothing of a frame that comes in now stays behind.
; Sending goes as eth_tx.s says. When engine 2 is STALLED again the frame is
; out, and the turn to listening is LINK of engine 3 and CTRL for engines 2,
; 0 and 3. That is 5 and 4 frames of the host's port, 16 and 13 us. A turn
; to listening before the frame is out leaves EN high. To give up a frame,
; or bytes that it has pushed, the host turns to sending once more.
;
; Listening, engine 3 sends link pulses, the host pops engine 2, and a frame
; may have 107 bytes, one less from a sender that is 2 % fast, or 82 if the
; host comes late. After a frame that came in, the byte for engine 0 and the
; 168 us are as above. After a frame of its own, and with a host that turns
; at once, the chip hears one that begins 15.5 us after EN fell, or later.
; The gap between two frames may be 9.6 us, so an answer that comes at once
; is lost. Nothing notices a collision.
;
; RX is a logic level and low while the line is idle: a port needs a
; transformer and a line receiver in front of it.
.pin RX 1
.cfg SHIFT 2               ; IN_RIGHT: least significant bit first
.cfg JMPPIN 1
.cfg CLKDIV 1

start: SET  Y, 8
quiet: JMP  PIN, start
       JMP  Y--, quiet         ; nine looks, two clocks apart
hunt:  JMP  !PIN, hunt
pre:   WAIT PIN RX, 0 [6]      ; clock 0: a fall, in the middle of a 0
       JMP  !PIN, hunt [2]     ; clock 7: the 1 behind it is high by now
       JMP  PIN, pre           ; high at 10 as well: a 0, the preamble goes on
       JMP  PIN, sfd           ; low at 10: a second 1. Its rise comes 12
       JMP  PIN, sfd           ; clocks after the fall
       JMP  !PIN, hunt
sfd:   JMP  byte [2]           ; and 6 before the next byte's first edge
high:  JMP  !PIN, got
       JMP  !PIN, got
       JMP  PIN, over
got:   IN   PIN RX, 1 [1]      ; clock 1: bit 0
       SET  Y, 5 [3]
bit:   IN   PIN RX, 1 [4]      ; bits 1 to 6
       JMP  Y--, bit
       IN   PIN RX, 1          ; bit 7
       PUSH NOBLOCK
       SET  X, 1               ; the host has something to pop
byte:  JMP  PIN, high          ; clock 46: high in the first half, a fall comes
       JMP  PIN, got
       JMP  PIN, got
       JMP  PIN, got
over:  JMP  !X, start
       PULL                    ; until the host asks for the next frame
       JMP  X--, start         ; X is 0 again

fifo:  PULL                    ; word 28
       MOV  ISR, OSR
       PUSH
       JMP  fifo
