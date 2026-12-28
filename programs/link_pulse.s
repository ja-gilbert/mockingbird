; 10BASE-T link pulse: one pulse of 100 ns every 16 ms, which is what an
; Ethernet port sends while it has no frame, and what tells the port at the
; other end that the link is up. Written by Claude; see docs/ai-use.md.
;
; This is the part of 10 Mbit Ethernet that fits at 50 MHz, the clock that the
; chip is signed off at. Frames need 60: programs/eth_tx.s, which has link
; pulses of its own. The pin is a logic level; a real port needs a line driver
; and a transformer behind it.
;
; CLKDIV 1, a tick of 20 ns. The pulse is 5 ticks. The wait is 98 turns of
; an outer loop around 256 turns of 32 ticks: 803,020 clocks from pulse to
; pulse, 16.06 ms, where IEEE 802.3 clause 14 asks for 16 ms +- 8 ms.
; MOV X, ~NULL loads 255, which SET cannot.
.pin TP 0
.cfg CLKDIV 1

pulse: SETP PIN TP, 1 [4]      ; high for 5 clocks: 100 ns
       SETP PIN TP, 0
       SET  Y, 97
outer: MOV  X, ~NULL           ; 255
inner: NOP  [15]
       JMP  X--, inner [15]    ; 256 x 32 clocks
       JMP  Y--, outer
       JMP  pulse
