// Formal properties for src/usb_line.v, U, R, S, N and L of README.md.
// Written by Claude (docs/ai-use.md).  Everything with an f_ name is this
// file's own and is written from docs/isa-v1.md, "Line unit" (the table, "The
// bit clock", "Receiving", "Sending"), sentence by sentence: a second unit
// that keeps what the section says a unit keeps and does at every edge what
// the section says.  It reads the unit's inputs and nothing of the unit.
// The statements U say that the unit shows at its ports what that second one
// shows, in every clock, for every input.  The unit's inputs are free: any
// LINEDIV (also INC 0, MOD 0 and a MOD below 4 times INC), ON and LOW in any
// clock, any levels on the two lines, a RECV in any clock.
    reg f_pv = 1'b0;                              // 0 only in clock 0
    always @(posedge clk) f_pv <= 1'b1;
    always @(*) if (!f_pv) assume (!rst_n);       // the first clock is a reset clock

    // ---- what the unit may take for granted of engine 0: "A SEND completes at
    //      once while HOLD is free and stalls while it is not", so ln_send is
    //      never 1 in a clock in which HELD is 1.  engine.sby proves that of
    //      every engine (E15c_send_fits) and chip.sby that the unit's strobes
    //      and flags are engine 0's (X2).  The task `open` leaves it out, and
    //      the proof fails, as it must: the unit then has HELD at 0 where
    //      "HELD is 1 from that edge".  Nothing is taken for granted of ln_take
    //      and ln_clear: they can come in any clock.
`ifndef F_OPEN
    always @(*) assume (!(ln_send && ln_held));
`endif

    // =========================================================================
    // The unit of the section
    // =========================================================================
    wire [7:0] f_inc = linediv[15:8];             // "15:8 INC, 7:0 MOD"
    wire [7:0] f_mod = linediv[7:0];
    // "Every edge at which ON is 0 leaves the unit in that state, as a chip reset does"
    wire       f_off = !rst_n || !on;

    reg [7:0] f_phase;                            // the bit clock
    reg       f_dp_q, f_dm_q;                     // D+ and D- at the edge before
    reg       f_level;                            // the level
    reg       f_last;                             // the level at the last look
    reg       f_pkt;                              // the receiver is in a packet
    reg [1:0] f_zeros;                            // 0 bits in a row before a packet; 3 stands for three or more
    reg [2:0] f_ones;                             // 1 bits in a row in a packet
    reg [2:0] f_nbits;                            // bits of a byte taken
    reg [6:0] f_bits;                             // those bits, each in its place: "the first of a byte its bit 0"
    reg [7:0] f_byte;                             // BYTE
    reg       f_waits, f_ended;                   // WAITS, ENDED
    reg [7:0] f_hold;                             // HOLD
    reg       f_held;                             // HELD
    reg       f_sends;                            // the unit is sending
    reg [7:0] f_cur;                              // the byte being sent
    reg [3:0] f_gone;                             // how many of its bits have gone out, 0 to 8
    reg [2:0] f_sent;                             // 1 bits sent in a row
    reg [1:0] f_tail;                             // the end of a packet: 0 not yet, 1 and 2 the two bits of
                                                  // both lines low, 3 the J after them
    reg       f_dp_o, f_dm_o;                     // the levels it drives for D+ and D-

    // ---- "The bit clock" ----------------------------------------------------
    // "If the unit is not sending and D+ or D- is low where it was high at the
    // edge before, the phase counts from 0 at this edge"
    wire       f_fell  = !f_sends && ((f_dp_q && !dp) || (f_dm_q && !dm));
    wire [7:0] f_p0    = f_fell ? 8'd0 : f_phase;
    // "the phase goes up by INC.  If the sum is MOD or more, MOD is taken off and
    // the edge is the end of a bit.  The sum has nine bits and the phase keeps
    // the low eight of the result."
    wire [8:0] f_sum   = {1'b0, f_p0} + {1'b0, f_inc};
    wire       f_bit_end = (f_sum >= {1'b0, f_mod});
    wire [8:0] f_less  = f_sum - {1'b0, f_mod};
    // "The middle of a bit is the edge at which the phase, before INC is added
    // and after a line that falls has made it 0, is at least MOD / 2 and less
    // than MOD / 2 + INC.  MOD / 2 is rounded down."
    wire [7:0] f_half  = {1'b0, f_mod[7:1]};
    wire       f_middle = (f_p0 >= f_half) && ({1'b0, f_p0} < {1'b0, f_half} + {1'b0, f_inc});
    // "The start.  At an edge at which HELD is 1 and the unit is not sending, it begins"
    wire       f_start = f_held && !f_sends;

    // ---- "Receiving" --------------------------------------------------------
    // "The level is D+, except at an edge with both lines high: there it is what
    // it was at the edge before."
    wire f_lvl   = (dp && dm) ? f_level : dp;
    wire f_low   = !dp && !dm;                    // both lines low
    // "The receiver looks at the line at the middle of a bit, if no byte is held
    // and the unit is not sending."
    wire f_look  = f_middle && !f_held && !f_sends;
    // "The bit is 1 if the level is what it was at the last look, and 0 if it has changed"
    wire f_one   = (f_lvl == f_last);
    // "A 1 after three or more of them is the last bit of SYNC: a packet begins"
    wire f_sync  = f_look && !f_pkt && !f_low && f_one && (f_zeros == 2'd3);
    // "After six, the next bit is the stuffed 0"; "Every other bit is a data bit"
    wire f_sixth = f_look && f_pkt && !f_low && (f_ones == 3'd6);
    wire f_data  = f_look && f_pkt && !f_low && (f_ones != 3'd6);
    // "Both lines low at a look inside a packet: ENDED becomes 1"; "If that bit
    // [the one after six] is a 1, the packet has ended for the unit"
    wire f_ends  = f_look && f_pkt && (f_low || (f_sixth && f_one));
    // "At the edge that takes in the eighth, BYTE becomes that byte and WAITS becomes 1."
    wire f_arrives = f_data && (f_nbits == 3'd7);

    // ---- "Sending": "At every end of a bit after the start, the first of these that applies"
    wire f_step  = f_sends && f_bit_end;
    wire f_stuff = f_step && (f_tail == 2'd0) && (f_sent == 3'd6);                    // 1: six 1 bits have gone out
    wire f_eop   = f_step && (f_tail == 2'd0) && !f_stuff && (f_gone == 4'd8) && !f_held;   // 2: the packet ends
    wire f_next  = f_step && (f_tail == 2'd0) && !f_stuff && !f_eop;                  // 3: the next bit goes out
    // "If all eight bits of the byte have gone out, the byte in HOLD becomes the byte being sent first"
    wire f_takes = f_next && (f_gone == 4'd8);
    wire f_obit  = f_takes ? f_hold[0] : f_cur[f_gone[2:0]];                          // "Bit 0 goes first"

    always @(posedge clk) begin
        if (f_off) begin
            // "ON = 0 holds the unit in its reset state: the phase is 0, no byte waits,
            // no packet has ended, no byte is held, it does not send, the receiver is
            // before a packet with all its counts at 0, and what it remembers of the
            // line is low: D+ and D- at the edge before, the level and the level at the
            // last look all count as 0."
            f_phase <= 8'd0;
            f_waits <= 1'b0; f_ended <= 1'b0; f_held <= 1'b0; f_sends <= 1'b0;
            f_pkt <= 1'b0; f_zeros <= 2'd0; f_ones <= 3'd0; f_nbits <= 3'd0;
            f_dp_q <= 1'b0; f_dm_q <= 1'b0; f_level <= 1'b0; f_last <= 1'b0;
            f_gone <= 4'd0; f_sent <= 3'd0; f_tail <= 2'd0;
        end else begin
            // ---- the bit clock.  "the phase becomes 0, also if a line falls there"
            f_phase <= f_start ? 8'd0 : f_bit_end ? f_less[7:0] : f_sum[7:0];
            // "D+ and D- at the edge before are kept up at every edge with ON = 1, also
            // while the unit sends"; the level "is kept up at every edge with ON = 1"
            f_dp_q  <= dp;
            f_dm_q  <= dm;
            f_level <= f_lvl;

            // ---- the receiver
            if (f_held || f_sends) begin
                // "While a byte is held or the unit sends the receiver does not look: at
                // every such edge it is put back to before a packet with its count of 0
                // bits at 0.  BYTE, WAITS and ENDED stay as they are."
                f_pkt   <= 1'b0;
                f_zeros <= 2'd0;
            end else if (f_look) begin
                // "Every look is a last look for the next one, also one that sees both
                // lines low, after which the level is remembered as low."
                f_last <= f_low ? 1'b0 : f_lvl;
                if (!f_pkt) begin
                    // "Before a packet the receiver counts 0 bits in a row.  A 1 after three
                    // or more of them is the last bit of SYNC: a packet begins, and the next
                    // bit is bit 0 of its first byte.  A 1 after fewer, or both lines low,
                    // sets the count back to 0."
                    if (f_low)        f_zeros <= 2'd0;
                    else if (!f_one)  f_zeros <= (f_zeros == 2'd3) ? 2'd3 : f_zeros + 2'd1;
                    else              f_zeros <= 2'd0;
                    if (f_sync) begin
                        // "A packet begins with that count at 1, for the last bit of SYNC,
                        // and with no bit of a byte taken."
                        f_pkt   <= 1'b1;
                        f_ones  <= 3'd1;
                        f_nbits <= 3'd0;
                    end
                end else if (f_ends) begin
                    // "the receiver is before a packet again, with its count of 0 bits at
                    // 0.  Bits of a byte that was not complete are dropped."
                    f_pkt   <= 1'b0;
                    f_zeros <= 2'd0;
                end else if (f_sixth) begin
                    // "it is dropped and the count starts again at 0"
                    f_ones  <= 3'd0;
                end else begin
                    // "Every other bit is a data bit, the first of a byte its bit 0."
                    f_bits[f_nbits] <= f_one;     // the eighth goes straight to BYTE, below
                    f_ones  <= f_one ? f_ones + 3'd1 : 3'd0;
                    f_nbits <= f_nbits + 3'd1;    // 0 follows 7: the next byte
                end
            end

            // ---- BYTE, WAITS and ENDED.  RECV: "WAITS becomes 0", "ENDED becomes 0".
            // "A flag that is set and taken at one edge stays set."  "A byte that still
            // waits is lost to the new one."
            if (ln_take)   f_waits <= 1'b0;
            if (ln_clear)  f_ended <= 1'b0;
            if (f_arrives) begin
                f_byte  <= {f_one, f_bits};
                f_waits <= 1'b1;
            end
            if (f_ends)    f_ended <= 1'b1;

            // ---- the sender
            if (f_start) begin
                // "it has the pads from this edge on and drives J, ... the byte in HOLD
                // becomes the byte being sent, HELD becomes 0, and the count of 1 bits
                // sent in a row is 0, whatever the packet before ended with."  "With LOW =
                // 0, J is D+ high and D- low.  With LOW = 1, J is D+ low and D- high."
                f_sends <= 1'b1;
                f_dp_o  <= !low_speed;
                f_dm_o  <= low_speed;
                f_cur   <= f_hold;
                f_held  <= 1'b0;
                f_gone  <= 4'd0;
                f_sent  <= 3'd0;
                f_tail  <= 2'd0;
            end else if (f_stuff) begin
                // "both lines change, and the count starts again"
                f_dp_o <= !f_dp_o;
                f_dm_o <= !f_dm_o;
                f_sent <= 3'd0;
            end else if (f_eop) begin
                // "the packet ends.  Both lines go low."
                f_dp_o <= 1'b0;
                f_dm_o <= 1'b0;
                f_tail <= 2'd1;
            end else if (f_next) begin
                if (f_takes) begin
                    f_cur  <= f_hold;
                    f_held <= 1'b0;
                    f_gone <= 4'd1;
                end else
                    f_gone <= f_gone + 4'd1;
                // "For a 0 both lines change and the count of 1 bits starts again, for a 1
                // they stay and it goes up."
                if (f_obit) f_sent <= f_sent + 3'd1;
                else begin
                    f_dp_o <= !f_dp_o;
                    f_dm_o <= !f_dm_o;
                    f_sent <= 3'd0;
                end
            end else if (f_step) begin
                // "Both lines stay low for two bits.  At the second end of a bit after they
                // went low, J is driven, and at the next end of a bit the unit stops sending
                // and gives the pads back."  "LOW is read when J is driven"
                if (f_tail == 2'd1) f_tail <= 2'd2;
                if (f_tail == 2'd2) begin
                    f_dp_o <= !low_speed;
                    f_dm_o <= low_speed;
                    f_tail <= 2'd3;
                end
                if (f_tail == 2'd3) begin
                    f_sends <= 1'b0;
                    f_tail  <= 2'd0;
                end
            end
            // "SEND fills HOLD, and HELD is 1 from that edge."  (Last, so it is also what
            // this unit does in the one case the section rules out, a SEND with HELD = 1.)
            if (ln_send) begin
                f_hold <= ln_wdata;
                f_held <= 1'b1;
            end
        end
    end

    // =========================================================================
    // The statements
    // =========================================================================
    // ---- U: in every clock the unit shows at its ports what the unit of the
    //      section shows.  BYTE is read only while WAITS is 1 (RECV), the two
    //      levels only while the unit sends, and the section gives neither a
    //      value at other times.
    always @(*) if (f_pv) begin
        U1_waits:   assert (ln_waits == f_waits);
        U2_ended:   assert (ln_ended == f_ended);
        U3_held:    assert (ln_held  == f_held);
        U4_sending: assert (sending  == f_sends);
        if (f_waits)
            U5_byte:   assert (ln_byte == f_byte);
        if (f_sends)
            U6_levels: assert (dp_out == f_dp_o && dm_out == f_dm_o);
        // the two registers of the section's table that no port shows at once
        U7_phase:   assert (phase == f_phase);
        if (f_held)
            U8_hold:   assert (tx_hold == f_hold);
    end

    // ---- R: "ON = 0 holds the unit in its reset state", said of the unit's own
    //      registers: after every edge with ON = 0 or rst_n low
    always @(posedge clk) if (f_pv && $past(f_off)) begin
        R1_off_flags:    assert (phase == 8'd0 && !ln_waits && !ln_ended && !ln_held && !sending);
        R2_off_receiver: assert (!rx_packet && rx_zeros == 2'd0 && rx_ones == 3'd0 && rx_count == 3'd0);
        R3_off_line:     assert (!dp_prev && !dm_prev && !level_prev && !seen);
    end

    // ---- S: four sentences of the section said of the unit directly, without
    //      the second unit.  They follow from U and L; a reader can check them
    //      against the section one by one.
    always @(posedge clk) if (f_pv && $past(!f_off)) begin
        // "While a byte is held or the unit sends the receiver does not look: ... it is put
        // back to before a packet with its count of 0 bits at 0.  BYTE, WAITS and ENDED
        // stay as they are", but for what a RECV takes
        if ($past(ln_held || sending))
            S1_no_look: assert (!rx_packet && rx_zeros == 2'd0 && ln_byte == $past(ln_byte)
                                && ln_waits == $past(ln_waits && !ln_take)
                                && ln_ended == $past(ln_ended && !ln_clear));
        // "SEND fills HOLD, and HELD is 1 from that edge."
        if ($past(ln_send))
            S2_send: assert (ln_held && tx_hold == $past(ln_wdata));
        // "So the edge after a SEND to the idle unit is the start": the pads, J, phase 0
        if ($past(ln_held && !sending))
            S3_start: assert (sending && phase == 8'd0 && dp_out == $past(!low_speed) && dm_out == $past(low_speed)
                              && !ln_held);
        // "A flag that is set and taken at one edge stays set", and a flag falls only to a RECV
        if ($past(ln_waits && !ln_take))
            S4_waits_stays: assert (ln_waits);
        if ($past(ln_ended && !ln_clear))
            S4_ended_stays: assert (ln_ended);
    end

    // ---- N: the counts have ends, in both directions: "A 1 after three or more",
    //      "After six, the next bit is the stuffed 0", "Six 1 bits have gone out in
    //      a row", and a byte has eight bits
    always @(*) if (f_pv) begin
        if (rx_packet)
            N1_ones_received: assert (rx_ones <= 3'd6);
        if (sending && f_tail == 2'd0) begin
            N2_ones_sent:     assert (tx_ones <= 3'd6);
            N3_bits_left:     assert (tx_left <= 4'd8);
        end
    end

    // ---- L: every other register of the unit is one of the second unit's, so
    //      the unit keeps nothing that the section does not name.  These make
    //      U provable by induction.  Where a register is not read it is not
    //      compared: the counts of 1 bits and of bits taken outside a packet,
    //      the bits of a byte not yet taken, what belongs to a byte being sent
    //      while none is.
    wire [6:0] f_taken = (7'd1 << f_nbits) - 7'd1;          // a 1 for each bit of the byte that is taken
    always @(*) if (f_pv) begin
        L1_line:     assert (dp_prev == f_dp_q && dm_prev == f_dm_q && level_prev == f_level && seen == f_last);
        L2_receiver: assert (rx_packet == f_pkt && rx_zeros == f_zeros);
        if (f_pkt) begin
            // the count of 0 bits is 0 all through a packet, so that it is 0 after it ("before
            // a packet again, with its count of 0 bits at 0") without being written at its end
            L2_in_packet: assert (f_zeros == 2'd0);
            L3_counts: assert (rx_ones == f_ones && rx_count == f_nbits);
            L3_bits:   assert (((rx_shift >> (3'd7 - f_nbits)) & f_taken) == (f_bits & f_taken));
        end
        if (f_sends)
            L4_tail:   assert (tx_eop == f_tail);
        if (f_sends && f_tail == 2'd0) begin
            L5_byte:   assert (tx_left == 4'd8 - f_gone && tx_ones == f_sent && tx_shift == (f_cur >> f_gone));
            L5_gone:   assert (f_gone <= 4'd8);
        end
    end

    // ---- reachability: the situations above happen (a search from reset over
    //      all inputs, up to the depth in line.sby) -----------------------------
    reg f_fs;                                  // since the reset: ON = 1, INC 1, MOD 4 (full speed at 48 MHz), no SEND
    always @(posedge clk) f_fs <= !rst_n ? 1'b1 : (f_fs && on && linediv == 16'h0104 && !ln_send);
    always @(posedge clk) if (f_pv && $past(f_pv)) begin
        // a byte is received at 4 clocks a bit: three 0 bits, a 1, then 0xA5
        C1_byte_at_4:      cover (f_fs && ln_waits && ln_byte == 8'hA5);
        // a byte arrives while one still waits, and at the very edge of a RECV
        C2_byte_lost:      cover ($past(f_arrives && f_waits && !ln_take && !f_off));
        C3_taken_and_set:  cover ($past(f_arrives && f_waits && ln_take && !f_off) && ln_waits);
        C4_end_taken_and_set: cover ($past(f_ends && f_ended && ln_clear && !f_off) && ln_ended);
        // a stuffed 0 is dropped; a seventh 1 ends the packet; both lines low ends it
        C5_stuffed:        cover ($past(f_sixth && !f_one && !f_off) && rx_packet);
        C6_seventh_one:    cover ($past(f_sixth && f_one && !f_off) && ln_ended && !rx_packet);
        C7_end:            cover ($past(f_ends && f_low && f_nbits == 3'd3 && !f_off) && ln_ended);
        // both lines low before a packet sets the count back
        C8_low_before:     cover ($past(f_look && !f_pkt && f_low && f_zeros == 2'd2 && !f_off) && rx_zeros == 2'd0);
        // a line that falls sets a phase that was not 0; the level stays low with both lines high at a look
        C9_fall_sets:      cover ($past(f_fell && f_phase != 8'd0 && !f_off && f_inc != 8'd0));
        C10_both_high:     cover ($past(f_look && dp && dm && !f_level && !f_off));
        // sending: the start at low speed, a stuffed 0 in a byte and after the last bit of a packet,
        // the held byte following without a gap, the end of a packet, and the pads given back
        C11_start_low:     cover ($past(f_start && low_speed && !f_off) && sending && !dp_out && dm_out);
        C12_stuff:         cover ($past(f_stuff && f_gone == 4'd3 && !f_off));
        C13_stuff_at_end:  cover ($past(f_stuff && f_gone == 4'd8 && !f_held && !f_off));
        C14_next_byte:     cover ($past(f_takes && !f_off) && !ln_held);
        C15_eop:           cover ($past(f_eop && !f_off) && sending && !dp_out && !dm_out);
        C16_pads_back:     cover ($past(f_sends && f_tail == 2'd3 && f_bit_end && !f_off) && !sending);
        // a SEND at the edge at which the packet ends: its byte starts a packet of its own
        C17_send_at_eop:   cover ($past(f_eop && ln_send && !f_off) && ln_held && sending);
        // ON goes to 0 while the unit sends; a line falls at the start edge and the phase is 0 all the same
        C18_off_sending:   cover ($past(f_sends && !on && rst_n) && !sending);
        C19_fall_at_start: cover ($past(f_start && f_dp_q && !dp && f_phase != 8'd0 && !f_off && f_inc != 8'd0) && phase == 8'd0);
        // the ninth bit of the sum ends a bit; MOD 0 makes every edge the middle of a bit
        C20_ninth_bit:     cover ($past(f_sum[8] && f_bit_end && !f_off && f_mod == 8'd255));
        C21_mod_0:         cover ($past(f_look && f_mod == 8'd0 && !f_off));
    end
