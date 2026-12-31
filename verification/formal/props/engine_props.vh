// Formal properties for src/engine.v, E1 to E13 of README.md.  Written by
// Claude (docs/ai-use.md).  Every f_ name is written from docs/isa-v0.md
// and docs/isa-v1.md (the CRC instruction from "CRC register" and "CRC of
// 32 bits", the next PC from "The last word" and "Far jump", fetch from
// "Program memory of 256 words", the limit of a WAIT from "WAIT with a
// limit"), decoding `instr` again from its bits;
// none of the engine's own decode wires (op, stall, fire, exec, taken,
// pc_next, ...) is used.  The engine's inputs are left completely free: any
// instruction word, any pins, any FIFO flags, any poly, any last word, tick
// and clr in any clock.
    reg f_pv = 1'b0;                       // 0 only in clock 0
    always @(posedge clk) f_pv <= 1'b1;
    always @(*) if (!f_pv) assume (!rst_n);       // the first clock is a reset clock

    // ---- the instruction word, by the table in isa-v0.md -------------------
    wire [3:0] f_op  = instr[15:12];
    wire [3:0] f_dly = (instr[15:12] == 4'd10) ? 4'd0 : instr[11:8];   // JMPF has no delay field
    wire [7:0] f_a   = instr[7:0];
    wire [3:0] f_n   = (f_a[2:0] == 3'd0) ? 4'd8 : {1'b0, f_a[2:0]};   // count, 0 means 8
    wire [3:0] f_grp = f_a[6:3];                                       // IN, OUT: first pin

    // ---- "only three things stall", and of them a WAIT with LIMIT (bit 6)
    //      "stalls only while X is not 0" ("WAIT with a limit") --------------
    wire f_limit    = (f_op == 4'd1) && f_a[6];        // bits 5:4 stay ignored
    wire f_blk_wait = (f_op == 4'd1) && (in_pins[f_a[3:0]] != f_a[7])
                      && !(f_a[6] && x == 8'd0);       // the limit has run out
    wire f_blk_pull = (f_op == 4'd5) && f_a[7] && tx_empty;
    wire f_blk_push = (f_op == 4'd4) && f_a[7] && rx_full;
    wire f_blocked  = f_blk_wait || f_blk_pull || f_blk_push;

    wire f_try  = tick && (delay == 4'd0) && !clr;   // this clock tries mem[pc]
    wire f_done = f_try && !f_blocked;               // and completes it at this edge

    // ---- JMP and JMPF: one table of conditions, numbered in arg[7:5] for JMP
    //      and in instr[11:9] for JMPF ("Far jump") --------------------------
    wire       f_jmp  = (f_op == 4'd0);
    wire       f_jmpf = (f_op == 4'd10);
    wire [2:0] f_cn   = f_jmpf ? instr[11:9] : f_a[7:5];
    reg f_cond;
    always @(*) case (f_cn)
        3'd0: f_cond = 1'b1;
        3'd1: f_cond = (x == 8'd0);
        3'd2: f_cond = (x != 8'd0);
        3'd3: f_cond = (y == 8'd0);
        3'd4: f_cond = (y != 8'd0);
        3'd5: f_cond = (x != y);
        3'd6: f_cond = in_pins[jmppin];
        3'd7: f_cond = !in_pins[jmppin];
    endcase
    // "The last word": a taken jump goes first, then word 0 follows word
    // `last`, and at every other word PC + 1 (word 0 follows word 255)
    wire [7:0] f_pc_next = (f_jmp  && f_cond) ? {pc[7:5], f_a[4:0]}     // stays in its page
                         : (f_jmpf && f_cond) ? f_a                     // any of the 256 words
                         : (pc == last)       ? 8'd0
                         :                      pc + 8'd1;

    // ---- IN and OUT data, bit by bit ---------------------------------------
    reg [7:0]  f_idata, f_odata;     // bit k pairs with pin f_grp + k
    reg [15:0] f_grp_mask;           // pins f_grp .. f_grp + n - 1, none beyond 15
    reg [15:0] f_grp_data;           // the OUT data laid on those pins
    integer fk;
    always @(*) begin
        f_idata = 8'd0; f_odata = 8'd0; f_grp_mask = 16'd0; f_grp_data = 16'd0;
        for (fk = 0; fk < 8; fk = fk + 1)
            if (fk < f_n) begin
                f_odata[fk] = out_right ? osr[fk] : osr[(8 - f_n + fk) & 7];
                if (f_grp + fk <= 15) begin
                    if (!f_a[7]) f_idata[fk] = in_pins[(f_grp + fk) & 15];
                    f_grp_mask[(f_grp + fk) & 15] = 1'b1;
                    f_grp_data[(f_grp + fk) & 15] = f_odata[fk];
                end
            end
    end
    wire [15:0] f_isr_wide = in_right ? (({8'd0, isr} >> f_n) | ({8'd0, f_idata} << (4'd8 - f_n)))
                                      : (({8'd0, isr} << f_n) | {8'd0, f_idata});
    wire [15:0] f_osr_wide = out_right ? ({8'd0, osr} >> f_n) : ({8'd0, osr} << f_n);

    // ---- MOV ---------------------------------------------------------------
    wire [2:0] f_dst = f_a[7:5];
    wire [1:0] f_mop = f_a[4:3];
    wire [2:0] f_src = f_a[2:0];
    reg  [7:0] f_msrc, f_mval;
    integer fm;
    always @(*) begin
        case (f_src)
            3'd0: f_msrc = x;
            3'd1: f_msrc = y;
            3'd2: f_msrc = isr;
            3'd3: f_msrc = osr;
            3'd6: f_msrc = crc[7:0];                   // CRCL
            3'd7: f_msrc = crc[15:8];                  // CRCH, still bits 15:8 of the 32
            default: f_msrc = 8'd0;                    // 4 = NULL; 5 is reserved and f_mov keeps it out
        endcase
        f_mval = f_msrc;
        if (f_mop == 2'd1) f_mval = ~f_msrc;
        if (f_mop == 2'd2) for (fm = 0; fm < 8; fm = fm + 1) f_mval[fm] = f_msrc[7 - fm];
    end
    wire f_mov = (f_op == 4'd6) && (f_dst <= 3'd4) && (f_src != 3'd5) && (f_mop != 2'd3);

    // ---- CRC (isa-v1.md, "CRC register" and "CRC of 32 bits") ---------------
    reg f_cbit;                                        // the bit the source gives
    always @(*) case (f_a[1:0])
        2'd0: f_cbit = out_right ? osr[0] : osr[7];    // OSR: the bit the next OUT of one bit sends
        2'd1: f_cbit = in_right  ? isr[7] : isr[0];    // ISR: the bit the last IN of one bit put there
        2'd2: f_cbit = in_pins[jmppin];                // PIN
        2'd3: f_cbit = crc[0];                         // SHIFT
    endcase
    reg [31:0] f_ones;                                 // a 1 in every bit up to the highest set bit of poly
    integer fc;
    always @(*) begin
        f_ones = 32'd0;
        for (fc = 0; fc < 32; fc = fc + 1)
            if ((poly >> fc) != 32'd0) f_ones[fc] = 1'b1;
    end
    wire [31:0] f_crc_bit  = {1'b0, crc[31:1]} ^ ((crc[0] ^ f_cbit) ? poly : 32'd0);
    wire [31:0] f_crc_load = f_a[1] ? {crc[15:0], crc[31:16]}        // SWAP, bit 0 ignored
                           : f_a[0] ? f_ones : 32'd0;                // ONES, ZERO
    wire [31:0] f_crc      = (f_op != 4'd9) ? crc : f_a[7] ? f_crc_load : f_crc_bit;

    // ---- the registers after an instruction that completes -----------------
    reg [7:0] f_x, f_y, f_isr, f_osr;
    always @(*) begin
        f_x = x; f_y = y; f_isr = isr; f_osr = osr;
        case (f_op)
            4'd0, 4'd10: begin                          // X-- and Y-- count on JMP and on JMPF
                if (f_cn == 3'd2 && f_cond) f_x = x - 8'd1;
                if (f_cn == 3'd4 && f_cond) f_y = y - 8'd1;
            end
            4'd2: f_isr = f_isr_wide[7:0];
            4'd3: f_osr = f_osr_wide[7:0];
            4'd4: f_isr = 8'd0;
            4'd5: f_osr = tx_empty ? x : tx_rdata;
            4'd6: if (f_mov) begin
                if (f_dst == 3'd0) f_x   = f_mval;
                if (f_dst == 3'd1) f_y   = f_mval;
                if (f_dst == 3'd2) f_isr = f_mval;
                if (f_dst == 3'd3) f_osr = f_mval;
            end
            4'd7: if (f_a[7]) f_y = {1'b0, f_a[6:0]}; else f_x = {1'b0, f_a[6:0]};
            default: ;                                  // WAIT, SETP, CRC, 11..15: a WAIT that
                                                        // completes leaves X alone, with LIMIT too
        endcase
    end

    // ---- E1..E6: what the next clock edge does, case by case ---------------
    wire [71:0] f_regs = {pc, x, y, isr, osr, crc};
    wire [63:0] f_but_x = {pc, y, isr, osr, crc};      // "Everything but X holds here too"
    always @(posedge clk) if (f_pv) begin
        if ($past(!rst_n)) begin
            E1_reset:  assert (f_regs == 72'd0 && delay == 4'd0 && !stalled);
        end else if ($past(clr)) begin
            E2_clr:    assert (pc == $past(start_pc) && f_regs[63:0] == 64'd0
                               && delay == 4'd0 && !stalled);
        end else if ($past(!tick)) begin
            E3_frozen: assert (f_regs == $past(f_regs) && delay == $past(delay)
                               && stalled == $past(stalled));
        end else if ($past(delay != 4'd0)) begin
            E4_delay:  assert (delay == $past(delay) - 4'd1 && f_regs == $past(f_regs)
                               && stalled == $past(stalled));
        end else if ($past(f_blocked)) begin
            E5_stall:  assert (stalled && delay == 4'd0 && f_but_x == $past(f_but_x));
            // "If it stalls, PC and all state hold" for every stall but that of a
            // WAIT with LIMIT, in which X goes down by one and was not 0
            if ($past(f_limit))
                E5_stall_counts: assert (x == $past(x) - 8'd1 && $past(x) != 8'd0);
            else
                E5_stall_x:      assert (x == $past(x));
        end else begin
            E6_done_ctl:  assert (!stalled && delay == $past(f_dly) && pc == $past(f_pc_next));
            E6_done_regs: assert (x == $past(f_x) && y == $past(f_y)
                                  && isr == $past(f_isr) && osr == $past(f_osr));
            E6_done_crc:  assert (crc == $past(f_crc));
        end
    end

    // ---- E12: fetch, the address the program memory reads at the coming edge
    //      ("Program memory of 256 words"): in every clock, whatever rst_n,
    //      tick and clr are, it is the value pc has after that edge ----------
    always @(posedge clk) if (f_pv)
        E12_fetch_is_next_pc: assert (pc == $past(fetch));
    always @(*)                                    // the same, case by case, also in clock 0
        E12_fetch_cases: assert (fetch == (!rst_n ? 8'd0 : clr ? start_pc
                                           : f_done ? f_pc_next : pc));

    // ---- E7: the engine reaches an instruction again within 15 ticks -------
    reg [4:0] f_since;                     // ticks spent in delay since the last try
    always @(posedge clk)
        if (!rst_n || clr)  f_since <= 5'd0;
        else if (tick)      f_since <= (delay == 4'd0) ? 5'd0 : f_since + 5'd1;
    always @(*) if (f_pv) begin
        E7_live:     assert (f_since <= 5'd15);
        E7_live_inv: assert ({1'b0, f_since} + {2'd0, delay} <= 6'd15);   // makes E7 inductive
    end

    // ---- E13: "X is the most ticks it stalls".  Two counts kept by the proof:
    //      f_x0 is X as the last instruction that completed left it (0 after a
    //      reset or a clr).  It is f_x of that clock: what the table makes of
    //      the registers before the edge, which for an instruction that does
    //      not write X is x itself; it is not read from x after the edge.
    //      f_lstalls is the number of ticks since then on which a WAIT with
    //      LIMIT stalled.
    //      X is then f_x0 less those ticks, so there are never more than f_x0 of
    //      them, and a WAIT with LIMIT that is tried after f_x0 of them
    //      completes "whatever the input shows" -------------------------------
    reg [7:0] f_x0, f_lstalls;
    always @(posedge clk)
        if (!rst_n || clr) begin f_x0 <= 8'd0; f_lstalls <= 8'd0; end
        else if (f_done)   begin f_x0 <= f_x;  f_lstalls <= 8'd0; end
        else if (f_try && f_limit) f_lstalls <= f_lstalls + 8'd1;
    always @(*) if (f_pv) begin
        E13_limit_left:  assert ({1'b0, x} + {1'b0, f_lstalls} == {1'b0, f_x0});
        E13_limit_most:  assert (f_lstalls <= f_x0);
        if (f_try && f_limit && f_lstalls == f_x0)
            E13_limit_ends: assert (f_done);
    end

    // ---- E8..E10: the strobes, in the clock they are given -----------------
    wire f_out  = f_done && (f_op == 4'd3);
    wire f_setp = f_done && (f_op == 4'd8);
    wire [15:0] f_we = f_out ? f_grp_mask : f_setp ? (16'd1 << f_a[3:0]) : 16'd0;
    wire [15:0] f_wd = f_out ? f_grp_data : ({15'd0, f_a[6]} << f_a[3:0]);
    always @(*) if (f_pv) begin
        // E8: FIFO strobes
        E8_pop:        assert (tx_pop  == (f_done && f_op == 4'd5 && !tx_empty));
        E8_push:       assert (rx_push == (f_done && f_op == 4'd4 && !rx_full));
        E8_drop:       assert (rx_drop == (f_done && f_op == 4'd4 &&  rx_full));
        E8_push_data:  assert (rx_wdata == isr);
        // the same facts as one would say them
        E8a_no_pop_empty:  assert (!(tx_pop  && tx_empty));
        E8b_no_push_full:  assert (!(rx_push && rx_full));
        E8c_push_xor_drop: assert (!(rx_push && rx_drop));
        E8d_blk_no_drop:   assert (!(rx_drop && instr[7]));
        // E9: pin strobes
        E9_out_we:  assert (out_we == (f_a[7] ? 16'd0 : f_we));
        E9_oe_we:   assert (oe_we  == (f_a[7] ? f_we : 16'd0));
        E9_out_wd:  assert (((out_wdata ^ f_wd) & out_we) == 16'd0);
        E9_oe_wd:   assert (((oe_wdata  ^ f_wd) & oe_we)  == 16'd0);
        // E10: nothing is strobed unless an instruction completes
        if (!f_done)
            E10_quiet: assert (!tx_pop && !rx_push && !rx_drop
                               && out_we == 16'd0 && oe_we == 16'd0);
    end
    // E11: a popped byte is the byte that lands in OSR
    always @(posedge clk) if (f_pv && $past(rst_n) && $past(tx_pop))
        E11_pop_to_osr: assert (osr == $past(tx_rdata));

    // ---- reachability ------------------------------------------------------
    always @(posedge clk) if (f_pv && $past(f_pv)) begin
        C1_stall_then_go: cover ($past(stalled) && !stalled && $past(rst_n && !clr));
        C2_delay15:       cover (f_since == 5'd15);
        C3_jmp_xdec:      cover ($past(rst_n && f_done && f_jmp && f_a[7:5] == 3'd2
                                       && f_cond) && x == 8'd5);
        C4_drop:          cover (rx_drop);
        C5_out8:          cover (f_out && f_n == 4'd8 && osr == 8'hA5 && !f_a[7] && f_grp == 4'd12);
        C6_wrap_pc:       cover ($past(pc) == 8'd63 && $past(last) == 8'd63 && pc == 8'd0
                                 && $past(rst_n && !clr));
        // CAN's polynomial: ONES gives 0x7FFF, and a 0 from the pin then shifts and xors
        C7_crc_can:       cover ($past(rst_n && f_done && f_op == 4'd9 && f_a[7:0] == 8'h02)
                                 && $past(crc) == 32'h7FFF && $past(poly) == 32'h4CD1 && crc == 32'h732E);
        // the register read by MOV: CRCH of 0xB001, the remainder of a good USB data packet
        C8_mov_crch:      cover ($past(rst_n && f_done && f_op == 4'd6 && f_a == 8'h07) && $past(crc) == 32'hB001
                                 && x == 8'hB0);
        // a far jump that is taken, out of the page, with X counted down
        C9_jmpf_xdec:     cover ($past(rst_n && f_done && f_jmpf && f_cn == 3'd2 && f_cond)
                                 && $past(pc) == 8'd3 && pc == 8'd200 && x == 8'd5);
        // PC above LAST runs on, through word 255 to word 0
        C10_wrap_255:     cover ($past(pc) == 8'd255 && $past(last) == 8'd63 && pc == 8'd0
                                 && $past(rst_n && !clr && f_done && !f_jmp && !f_jmpf));
        // Ethernet's polynomial: ONES gives all 32 bits, and a step from there
        C11_crc_eth:      cover ($past(rst_n && f_done && f_op == 4'd9 && f_a[7:0] == 8'h02)
                                 && $past(crc) == 32'hFFFFFFFF && $past(poly) == 32'hEDB88320
                                 && $past(in_pins[jmppin]) && crc == 32'h7FFFFFFF);
        // SWAP: the halves change places
        C12_crc_swap:     cover ($past(rst_n && f_done && f_op == 4'd9 && f_a[7:0] == 8'h82)
                                 && $past(crc) == 32'hDEBB20E3 && crc == 32'h20E3DEBB);
        // a JMP not taken at word LAST is followed by word 0
        C13_last_jmp:     cover ($past(rst_n && f_done && f_jmp && !f_cond) && $past(pc) == 8'd40
                                 && $past(last) == 8'd40 && pc == 8'd0);
        // a WAIT with LIMIT whose limit runs out: X was 3, the fourth look completes
        // with the input still at the wrong level, and the delay of 2 follows
        C14_limit_out:    cover ($past(rst_n && f_done && f_limit && in_pins[f_a[3:0]] != f_a[7])
                                 && $past(f_x0) == 8'd3 && $past(f_lstalls) == 8'd3
                                 && x == 8'd0 && delay == 4'd2 && !stalled);
        // one whose input comes at the third look: of X = 7, 5 ticks are left
        C15_limit_came:   cover ($past(rst_n && f_done && f_limit && in_pins[f_a[3:0]] == f_a[7])
                                 && $past(f_x0) == 8'd7 && $past(f_lstalls) == 8'd2 && x == 8'd5);
    end
