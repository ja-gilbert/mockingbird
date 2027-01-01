; Infrared remote control receiver, the NEC protocol, behind a receiver
; module that takes the 38 kHz carrier off: its output is low for as long
; as a burst lasts.
; Written by Claude; see docs/ai-use.md.
;
; A frame is a burst of 9 ms, a pause of 4.5 ms, 32 bits and a last burst.
; A bit is a burst of 562.5 us and a pause: 1.125 ms from burst to burst is
; a 0, 2.25 ms is a 1. The low bit of each byte comes first. A repeat code,
; sent while a key is held, is the burst of 9 ms, a pause of 2.25 ms and
; one burst.
;
; For the host. Pop four bytes at a time (mockingbird/nec.py):
;   a frame          its four bytes: address, address inverted, command,
;                    command inverted, or a 16-bit address in the first two.
;                    The host checks that the last two are inverses.
;   a repeat code    0, 0, 0 and a byte from 1 to 47: how much of the 3.4
;                    ms was left when the burst came, in steps of 70 us,
;                    16 as a rule.
;   a broken frame   its whole bytes, the bits of the byte it broke off in,
;                    and 0 for the rest. Its last two bytes are never
;                    inverses, unless it is the frame that was sent.
; PUSH waits for the host: a full RX FIFO costs frames and never the count
; of four.
;
; A tick is 35.16 us with CLKDIV 1758: 32 ticks are the 1.125 ms of a 0.
; A bit is told by when the next burst comes. After a 0 the program is in
; that burst: it waits for its end and looks at the line 0.8 ms later.
; After a 1 it waits for the next burst; 0.9 ms into it the burst has to
; be over, or it is a leader and the frame broke off; it looks at the line
; 1.3 ms into it. Low is the next burst, a 0. A leader is a burst of 2 ms
; or more, and the pause after it is a repeat code's below 3.4 ms. Remote
; controls from 15 % fast to 15 % slow are read.
;
; What it does not do: its WAITs have no time limit, so the rest of a
; frame that breaks off is only pushed when the next burst comes, and the
; bit of its last burst is read as a 1. A WAIT can have a limit since
; 2026-12-31 (docs/isa-v1.md, "WAIT with a limit"); this program is older
; and does not use it. It does not check the inverted bytes.
; It has no filter: a burst of 2 ms of anything is a leader. It knows no
; other protocol.
.pin IR 0
.cfg SHIFT 2               ; the low bit first
.cfg JMPPIN 0
.cfg CLKDIV 1758

start: WAIT PIN IR, 0          ; a burst
lchk:  SET  X, 27              ; is it a leader: low for 2 ms more?
lead:  JMP  PIN, start
       JMP  X--, lead
       WAIT PIN IR, 1          ; the leader is over
       SET  X, 47
gap:   JMP  !PIN, repeat       ; a burst within 3.4 ms: a repeat code
       JMP  X--, gap
       SET  Y, 3               ; four bytes
       SET  X, 8               ; of eight bits
one:   WAIT PIN IR, 0 [15]     ; the next burst begins
       NOP  [9]
       JMP  PIN, count [4]     ; 0.9 ms into it the burst is over
long:  PUSH                    ; or it is a leader and the frame broke off:
       JMP  Y--, long          ; fill its four bytes
       JMP  lchk               ; and take the leader
look:  NOP  [5]
in:    IN   PIN IR, 1          ; low: the next burst has begun, a 0
       JMP  PIN, one           ; a 1: the next burst comes later
       WAIT PIN IR, 1 [15]     ; a 0: its burst ends
count: JMP  X--, look
       PUSH                    ; eight bits are in
       JMP  Y--, next
       JMP  lchk               ; the last burst, or the next leader
next:  SET  X, 7 [2]
       JMP  in
repeat: SET  Y, 2
zero:  PUSH                    ; ISR is 0 here
       JMP  Y--, zero
       MOV  ISR, X             ; what was left of the count
       PUSH
       JMP  start
