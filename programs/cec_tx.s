; HDMI CEC initiator: sends a message on the one-wire bus between a TV and
; its players and reads the acknowledge bit of every byte. Written by
; Claude; see docs/ai-use.md.
;
; One pin, CEC, a bidirectional pad on the bus with its pull-up. The pad is
; low when driven and let go otherwise. A message is a start bit, the line
; low for 3.7 ms of 4.5, and blocks of ten bits: eight of data, the top bit
; first, the bit EOM, 1 in the last block, and the acknowledge bit. A bit
; is 2.4 ms and begins with the line low: for 0.6 ms it is a 1, for 1.5 ms
; a 0. The initiator sends the acknowledge bit as a 1. The follower that a
; message is for holds the line low to make it a 0; in a message to all,
; a 0 is a follower that refuses it.
;
; For the host (mockingbird/cec.py). Push two bytes for every block: a
; control byte, then the data byte. The control byte is 0x00 for the last
; block; before that 0xFF in a message to one follower and 0xFE in a
; message to all. Pop one byte for every block: its acknowledge bit as
; the line had it.
;
; After the last block the next two bytes begin a new message. After a
; block before the last whose acknowledge bit is not the one its control
; byte names, 0 for 0xFF and 1 for 0xFE, the message ends: nobody took
; it, or somebody refused it. The program then stops, with the line let
; go, until the host clears the engine, which also drops what was left
; of the message. The host has no time limit for that.
;
; Before every start bit the program waits until it has seen the line
; high at 62 looks, 2 ticks apart: 18.3 ms. After its own message that is
; 7.6 bit times past the end of the last bit, where the bus asks 7 of an
; initiator that sends again; after another's it is 6.8 or more, where
; the bus asks 5.
;
; It does not listen while it sends: another initiator that begins in the
; same instant is not seen here, and shows in the acknowledge bits.
;
; Ticks, 150 us each with CLKDIV 7500. A bit is 16 ticks: low for 4, then
; for 6 more if it is a 0. The data bit goes to the pad's enable,
; inverted, with OUT DIR: no test of the bit. The acknowledge bit is read
; at tick 7, 1.05 ms, where the bus puts the look, and lasts 17 ticks,
; 2.55 ms where the bus allows 2.75: the next block's two bytes are
; fetched in it. The start bit is low for 24 ticks of 30, 3.6 ms of 4.5.
;
; The program waits for the host only with the line let go. Bytes that
; come late make the bit before them longer.
.pin CEC 8                 ; a bidirectional pad
.cfg SHIFT 0               ; the top bit first, both ways
.cfg JMPPIN 8
.cfg CLKDIV 7500

init:  SETP DIR CEC, 0         ; let go, whatever was there before
       SETP PIN CEC, 0         ; the pad's level when it is driven
wait:  PULL                    ; the control byte of a message's first block
again: SET  X, 61
free:  JMP  !PIN, again        ; low: someone is sending; count again
       JMP  X--, free          ; high at 62 looks, 2 ticks apart
       SETP DIR CEC, 1 [15]    ; the start bit: low for 24 ticks
       SETP DIR CEC, 1 [7]
       SETP DIR CEC, 0 [1]     ; ticks 24 and 25
data:  MOV  Y, OSR             ; the control byte
       PULL                    ; the data byte
       MOV  OSR, ~OSR          ; a 0 holds the line low
       SET  X, 7
bit:   SETP DIR CEC, 1 [3]     ; ticks 0 to 3: every bit begins low
       OUT  DIR CEC, 1 [5]     ; ticks 4 to 9: low for a 0
       SETP DIR CEC, 0 [4]     ; ticks 10 to 14
       JMP  X--, bit           ; tick 15
       SETP DIR CEC, 1 [2]     ; EOM: ticks 0 to 2
       MOV  OSR, Y             ; tick 3: 0x00 lets the line go, a 1
       OUT  DIR CEC, 1 [5]     ; ticks 4 to 9
       SETP DIR CEC, 0 [5]     ; ticks 10 to 15
       SETP DIR CEC, 1 [3]     ; the acknowledge bit: a 1 from here
       SETP DIR CEC, 0 [2]     ; ticks 4 to 6
       IN   PIN CEC, 1         ; tick 7: 0 if a follower holds the line
       MOV  X, ~ISR            ; tick 8: 0xFF for a 0, 0xFE for a 1
       PUSH                    ; tick 9
       JMP  X!=Y, end          ; tick 10: the last block, or not as asked
       PULL                    ; tick 11: the next block's control byte
       JMP  data               ; tick 12; the next bit begins at tick 17
end:   JMP  !Y, wait           ; the last block: a new message
stop:  JMP  stop               ; not as asked: until the host clears
