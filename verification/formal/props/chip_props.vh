// Formal properties for the whole chip, named as in README.md.  Written by
// Claude (docs/ai-use.md).  The f_ names are this file's own; the
// others are the chip's signals, made visible by `expose` (see chip_formal.v).
    reg f_pv = 1'b0;                              // 0 only in clock 0
    always @(posedge clk) f_pv <= 1'b1;
    always @(*) if (!f_pv) assume (!rst_n);       // the first clock is a reset clock

    wire       f_cs_n = in_s2[5];                 // host pins after the synchronizer
    // the host frame's command, decoded again from the port's outputs
    wire       f_cfg  = cmd_valid && (cmd == 3'd2);
    reg  [7:0] f_head;                            // rx_head as loaded into the reply
    always @(posedge clk) if (h_latch && !f_cs_n) f_head <= rx_head_sel;
    // "window": from the load of the reply to the command of the same frame
    wire f_win = (h_cnt >= 5'd8 && h_cnt <= 5'd23 && !h_latch) || cmd_valid;

    // ---- H: host port bookkeeping the other proofs lean on ------------------
    always @(*) if (f_pv) begin
        H1_cnt_range: assert (h_cnt <= 5'd24);
        H2_cmd_at_24: assert (!cmd_valid || h_cnt == 5'd24);
        H3_latch_at_8: assert (!h_latch || h_cnt == 5'd8);
    end

        // ---- G: the command that executes is the frame the host clocked in -----
    //      f_sh and f_n are this file's own copy of "the bits received so far",
    //      taken straight from the synchronized pins.
    wire       f_sck  = in_s2[6];
    wire       f_mosi = in_s2[7];
    reg        f_sck_q;
    reg [23:0] f_sh;
    reg [4:0]  f_n;
    always @(posedge clk) begin
        if (!rst_n) begin
            f_sck_q <= 1'b0; f_sh <= 24'd0; f_n <= 5'd0;
        end else begin
            f_sck_q <= f_sck;
            if (f_cs_n) f_n <= 5'd0;
            else if (f_sck && !f_sck_q && f_n != 5'd24) begin
                f_sh <= {f_sh[22:0], f_mosi};
                f_n  <= f_n + 5'd1;
            end
        end
    end
    wire [23:0] f_sh_eng = f_sh >> (f_n - 5'd5);   // from the 8th bit on: eng in bits 1:0
    always @(*) if (f_pv) begin
        G1_count:  assert (h_cnt == f_n && h_sck_d == f_sck_q);
        G2_bits:   assert (h_sh_in == f_sh);
        G3_eng:    assert (f_n < 5'd8 || h_latch || eng == f_sh_eng[1:0]);
        if (cmd_valid)
            G4_frame: assert (cmd == f_sh[23:21] && eng == f_sh[20:19]
                              && reg_addr == f_sh[18:16] && data == f_sh[15:0]);
    end

    // (inside the per-engine loop the property names are comments: Yosys does
    //  not accept a label on an assertion that is repeated for each engine)
    // H4: the command pulse comes in the clock after the 24th bit is counted,
    //     and at no other time
    always @(posedge clk) if (f_pv)
        H4_cmd_pulse: assert (cmd_valid == ($past(rst_n) && $past(f_n) == 5'd23 && f_n == 5'd24));

    genvar fe, fd;
    generate for (fe = 0; fe < NE; fe = fe + 1) begin : f_e
        wire [1:0]  src    = link[3*fe +: 2];             // LINK.SRC of engine fe
        wire        en     = link[3*fe + 2];              // LINK.EN
        wire [4:0]  tx_cnt = tx_wp[5*fe +: 5] - tx_rp[5*fe +: 5];
        wire [4:0]  rx_cnt = rx_wp[5*fe +: 5] - rx_rp[5*fe +: 5];
        wire [15:0] lst    = last[16*fe +: 16];
        wire [15:0] dcnt   = divcnt[16*fe +: 16];
        wire here    = cmd_valid && (eng == fe);
        wire h_push  = here && (cmd == 3'd3) && accept_push;   // host PUSH executes
        wire h_pop   = here && (cmd == 3'd4) && accept_pop;    // host POP executes
        wire h_div   = here && (cmd == 3'd2) && (reg_addr == 3'd0);   // CLKDIV write
        wire h_ctrl  = here && (cmd == 3'd2) && (reg_addr == 3'd1);   // CTRL write

        // ---- link routing, written again from docs/isa-v1.md "Links" --------
        reg f_winner, f_linked;      // fe is the highest engine linked to its source;
        integer j;                   // fe's RX FIFO is named by an enabled link
        always @(*) begin
            f_winner = en;
            f_linked = 1'b0;
            for (j = 0; j < NE; j = j + 1) begin
                if (j > fe && link[3*j + 2] && link[3*j +: 2] == src) f_winner = 1'b0;
                if (link[3*j + 2] && link[3*j +: 2] == fe) f_linked = 1'b1;
            end
        end
        wire f_move = f_winner && !rx_empty[src] && !tx_full[fe];   // a byte crosses into TX fe
        reg  [2:0] f_takers;         // links taking a byte out of RX fe in this clock
        always @(*) begin
            f_takers = 3'd0;
            for (j = 0; j < NE; j = j + 1)
                if (link_move[j] && link[3*j +: 2] == fe) f_takers = f_takers + 3'd1;
        end

        always @(*) if (f_pv) begin
            // ---- S: who drives each FIFO port (structure) -------------------
            /*S1_tx_push*/ assert (txf_push[fe] == (h_push || link_move[fe]));
            /*S2_tx_pop*/ assert (txf_pop[fe]  == tx_pop[fe]);
            /*S3_rx_push*/ assert (rxf_push[fe] == rx_push[fe]);
            /*S4_rx_pop*/ assert (rxf_pop[fe]  == (h_pop || link_pop[fe]));
            /*S5_flush*/ assert (txf_flush[fe] == clr[fe] && rxf_flush[fe] == clr[fe]);

            // ---- K: no byte is lost or duplicated at a handoff --------------
            /*K1_tx_count*/ assert (tx_cnt <= 5'd16);
            /*K1_rx_count*/ assert (rx_cnt <= 5'd16);
            /*K2_tx_never_pushed_full*/ assert (!(txf_push[fe] && tx_full[fe]));
            /*K2_rx_never_pushed_full*/ assert (!(rxf_push[fe] && rx_full[fe]));
            /*K3_tx_never_popped_empty*/ assert (!(txf_pop[fe] && tx_empty[fe]));
            /*K3_rx_never_popped_empty*/ assert (!(rxf_pop[fe] && rx_empty[fe]));
            /*K4_host_or_link_push*/ assert (!(h_push && link_move[fe]));
            /*K5_host_or_link_pop*/ assert (!(h_pop  && link_pop[fe]));
            /*K6_pop_is_reply_byte*/ assert (!h_pop  || rx_rdata[8*fe +: 8] == f_head);
            /*K7_push_is_frame_byte*/ assert (!h_push || txf_wdata[8*fe +: 8] == data[7:0]);
            /*K8_engine_push_is_isr*/ assert (rxf_wdata[8*fe +: 8] == rx_wdata[8*fe +: 8]);
            /*K9_no_host_on_linked*/ assert (!(h_push && en) && !(h_pop && rx_linked[fe]));

            // ---- L: links ---------------------------------------------------
            /*L1_move*/ assert (link_move[fe] == f_move);
            /*L2_linked*/ assert (rx_linked[fe] == f_linked);
            /*L3_one_taker*/ assert (f_takers <= 3'd1);                 // never copied to two engines
            /*L4_pop_iff_taker*/ assert (link_pop[fe] == (f_takers == 3'd1));
            /*L5_carries_head*/ assert (!link_move[fe] || txf_wdata[8*fe +: 8] == rx_rdata[8*src +: 8]);

            // ---- helper invariants (make K2..K6 provable by induction) ------
            /*I1_clr_after_cmd*/ assert (!clr[fe] || ((h_cnt == 5'd24 || h_cnt == 5'd0)
                                                   && !cmd_valid && !h_latch));
            if (f_win && eng == fe && accept_push)
                /*I2_push_ack_holds*/ assert (!tx_full[fe] && !en);
            if (f_win && eng == fe && accept_pop)
                /*I3_pop_ack_holds*/ assert (!rx_empty[fe] && !rx_linked[fe]
                                           && rx_rdata[8*fe +: 8] == f_head);
        end

        // ---- M: the memory macro's pins (docs/isa-v1.md, "Program memory of
        //      256 words").  The macro's output is free in this proof, so
        //      these say what the chip asks of the macro, not what it holds.
        wire [7:0] f_ptr  = ptr[8*fe +: 8];
        wire [7:0] f_pc   = pc[8*fe +: 8];
        wire [7:0] f_addr = m_addr[8*fe +: 8];
        wire f_prog = here && (cmd == 3'd1) && !run[fe];   // a PROG word to a stopped engine
        wire f_peek = here && (cmd == 3'd5) && !run[fe];   // a PEEK to a stopped engine
        reg       f_read_q;       // at the last edge the macro read a word and wrote none,
        reg [7:0] f_addr_q;       // at this address
        always @(posedge clk) begin
            f_read_q <= m_men[fe] && m_ren[fe] && !m_wen[fe];
            f_addr_q <= f_addr;
        end
        always @(*) if (f_pv) begin
            // one port, on the chip's clock, all 16 bits, the self-test off:
            // it writes or it reads, in every clock
            /*M1_one_port*/ assert (m_clk[fe] == clk && m_men[fe] && m_ren[fe] == !m_wen[fe]
                                    && m_bm[16*fe +: 16] == 16'hFFFF
                                    && !m_bist_en[fe] && !m_bist_clk[fe]);
            // a word is written by a PROG frame to a stopped engine and by
            // nothing else: at PTR, the frame's 16 bits
            /*M2_write*/ assert (m_wen[fe] == f_prog);
            if (f_prog)
                /*M2_word*/ assert (f_addr == f_ptr && m_din[16*fe +: 16] == data);
            // a PEEK reads at PTR
            if (f_peek)
                /*M3_peek*/ assert (f_addr == f_ptr);
            // while an engine runs its macro is never written, whatever the host sends
            if (run[fe])
                /*M5_running*/ assert (!m_wen[fe] && m_ren[fe]);
            // "in every clock in which an instruction can execute, instr is
            // the word at pc": the macro's output is the word it read at pc
            // at the last edge.  Shown for every clock in which the engine runs.
            if (run[fe])
                /*M6_word_at_pc*/ assert (f_read_q && f_addr_q == f_pc);
            // instr is the macro's output; engine 0 can be given its copy instead
            if (fe != 0 || !fallback)
                /*M7_instr*/ assert (instr[16*fe +: 16] == sram_dout[16*fe +: 16]);
        end
        always @(posedge clk) if (f_pv) begin
            // in every other clock the macro reads at fetch: at the value pc
            // has after that edge.  Also in a reset clock and in the clock of a clr.
            if ($past(!f_prog && !f_peek))
                /*M4_fetch*/ assert (f_read_q && f_addr_q == f_pc);
            // ---- P: PTR.  It moves on after a word written and after a word read back
            if ($past(!rst_n))
                /*P1_reset*/ assert (f_ptr == 8'd0);
            else if ($past(f_prog || f_peek))
                /*P2_next*/ assert (f_ptr == $past(f_ptr) + 8'd1);        // 0 follows 255
            else if ($past(here && cmd == 3'd2 && reg_addr == 3'd5))
                /*P3_set*/ assert (f_ptr == $past(data[7:0]));
            else
                /*P4_hold*/ assert (f_ptr == $past(f_ptr));
        end

        // ---- O: a dropped byte is always reported ---------------------------
        always @(posedge clk) if (f_pv && $past(rst_n)) begin
            if ($past(rx_drop[fe]))
                /*O1_drop_sets_ovf*/ assert (rx_ovf[fe]);
            if ($past(rx_ovf[fe] && !clr[fe] && !(h_ctrl && data[2])))
                /*O2_ovf_sticky*/ assert (rx_ovf[fe]);
        end

        // ---- R: the host can always stop, start and restart an engine -------
        always @(posedge clk) if (f_pv) begin
            if ($past(!rst_n))
                /*R1_reset*/ assert (!run[fe] && !clr[fe]);
            else if ($past(h_ctrl))
                /*R2_ctrl*/ assert (run[fe] == $past(data[0]) && clr[fe] == $past(data[1]));
            else
                /*R3_hold*/ assert (run[fe] == $past(run[fe]) && !clr[fe]);
        end

        // ---- D: the tick divider --------------------------------------------
        // f_gap: clocks since this engine's divider was last restarted
        // f_dirty: CLKDIV was written while the engine was running, since then
        // f_wait: clocks since the last tick, stop, CLR or CLKDIV write
        reg [16:0] f_gap, f_wait;
        reg        f_dirty;
        wire f_restart = !rst_n || !run[fe] || clr[fe] || tick[fe];
        always @(posedge clk) begin
            f_gap   <= f_restart ? 17'd0 : f_gap + 17'd1;
            f_dirty <= f_restart ? 1'b0 : (f_dirty || h_div);
            f_wait  <= (f_restart || h_div) ? 17'd0 : f_wait + 17'd1;
        end
        wire [15:0] f_togo = lst - dcnt;         // clocks until the tick, modulo 65536
        always @(*) if (f_pv) begin
            /*D1_stopped_no_tick*/ assert (run[fe] || !tick[fe]);
            /*D2_stopwatch*/ assert (dcnt == f_gap[15:0]);
            if (!f_dirty) begin
                /*D3_exact_range*/ assert (f_gap <= {1'b0, lst});
                /*D3_exact_tick*/ assert (tick[fe] == (run[fe] && f_gap == {1'b0, lst}));
            end
            /*D4_bounded*/ assert (f_wait <= 17'd65535);
            /*D4_bounded_inv*/ assert (f_wait + {1'b0, f_togo} <= 17'd65535);
            /*D5_last*/ assert (lst == ((clkdiv[16*fe +: 16] <= 16'd1) ? 16'd0
                                            : clkdiv[16*fe +: 16] - 16'd1));
        end
`ifdef F_LIMIT
        // the documented CLKDIV limit (README.md, "What the proofs turned up"):
        // a running engine that has gone longer than its CLKDIV period without a
        // tick.  D3 says
        // this cannot happen unless CLKDIV was written while it ran; this asks
        // the tool for an example where it does happen.
        if (fe == 1) begin : f_x1
            always @(posedge clk) if (f_pv)
                cover (run[fe] && f_dirty && f_gap > {1'b0, lst} + 17'd3);
        end
`endif
    end endgenerate

    // ---- B: the read-back register (docs/isa-v1.md, "Reading the program
    //      memory back").  f_way: a word is on its way, which is the one clock
    //      after a PEEK to a stopped engine; f_who: from which engine's macro.
    wire      f_peeks = cmd_valid && (cmd == 3'd5) && !run[eng];
    reg       f_way;
    reg [1:0] f_who;
    always @(posedge clk) begin
        f_way <= rst_n && f_peeks;
        f_who <= eng;
    end
    wire [15:0] f_out_who = sram_dout[16*f_who +: 16];
    always @(posedge clk) if (f_pv) begin
        // the word the macro read at PTR at the command edge (M3) is in the
        // register two edges after that edge, and the register changes at no other time
        if ($past(!rst_n))     B1_reset: assert (readback == 16'd0);
        else if ($past(f_way)) B2_word:  assert (readback == $past(f_out_who));
        else                   B3_hold:  assert (readback == $past(readback));
        // FALLBACK: a write to register 7 of engine 0's second bank, taken
        // only while engine 0 is stopped
        if ($past(!rst_n))     Y1_reset: assert (!fallback);
        else if ($past(cmd_valid && cmd == 3'd6 && eng == 2'd0 && reg_addr == 3'd7 && !run[0]))
                               Y2_write: assert (fallback == $past(data[0]));
        else                   Y3_hold:  assert (fallback == $past(fallback));
    end
    always @(*) if (f_pv) begin
        // a reply is never loaded in the one clock in which a word is on its
        // way, so a reply holds a word the register has kept for a while
        B4_settled:     assert (!(f_way && h_latch));
        B4_settled_inv: assert (!f_way || ((h_cnt == 5'd24 || h_cnt == 5'd0) && !cmd_valid && !h_latch));
    end

`ifdef F_GUIDE
    // ---- search aid, for the cover and limit runs ONLY (never for a proof):
    //      the host's CS and SCK follow one fixed pattern, a 24-bit frame every
    //      50 clocks, and there is no second reset.  MOSI, every other pin and
    //      the output of the memory macros stay free.  This only narrows where the tool
    //      looks for an example; an example it finds is a real run of the chip.
    reg [5:0] f_ph = 6'd0;                       // position in the 50-clock frame
    always @(posedge clk) f_ph <= (!rst_n || f_ph == 6'd49) ? 6'd0 : f_ph + 6'd1;
    always @(*) begin
        if (f_pv) assume (rst_n);
        assume (ui_in[5] == (f_ph < 6'd2));              // CS high 2 clocks, low 48
        assume (ui_in[6] == (f_ph >= 6'd2 && f_ph[0]));  // SCK: 24 pulses, 1 high, 1 low
    end
`endif

    // ---- reachability: the handoffs above really happen ---------------------
    //      (a search from reset over all pin sequences, up to the depth in chip.sby)
    reg [3:0] f_seen_push = 4'd0;        // engine pushes into RX FIFO 0 since reset
    always @(posedge clk)
        if (!rst_n) f_seen_push <= 4'd0;
        else if (rxf_push[0] && f_seen_push != 4'd15) f_seen_push <= f_seen_push + 4'd1;
`ifndef F_LIMIT
    always @(posedge clk) if (f_pv) begin
        V1_host_push:  cover (cmd_valid && cmd == 3'd3 && accept_push && data[7:0] == 8'h3C);
        V2_push_refused: cover (cmd_valid && cmd == 3'd3 && !accept_push);
        V3_host_pop:   cover (cmd_valid && cmd == 3'd4 && accept_pop && f_head == 8'hA5);
        V4_pop_refused: cover (cmd_valid && cmd == 3'd4 && !accept_pop && h_cnt == 5'd24);
        V5_link_move:  cover (link_move != 4'd0);
        V6_drop:       cover (rx_drop != 4'd0);
        V7_div_tick:   cover (tick[1] && last[31:16] == 16'd6);
        V8_pull:       cover (tx_pop != 4'd0);
        // README.md, "What the proofs turned up": engine 1's TX is linked to
        // engine 0's RX, and a byte crosses in the very clock of engine 0's CLR.
        // One clock later the byte is in TX 1 and RX 0 is empty.
        V9_link_in_source_clr: cover ($past(rst_n && link_move[1] && link[5:3] == 3'b100
                                            && clr[0] && !clr[1])
                                      && (tx_wp[9:5] - tx_rp[9:5])
                                         == $past(tx_wp[9:5] - tx_rp[9:5]) + 5'd1
                                      && rx_empty[0]);
        // a word read back: the PEEK two clocks ago, the macro's word now in the register
        V10_read_back: cover ($past(f_way) && readback == 16'hC0DE);
        // engine 0 executes with FALLBACK set
        V11_fallback_tick: cover (fallback && tick[0]);
        // a running engine is sent a PROG frame and a PEEK frame
        V12_prog_running: cover (cmd_valid && cmd == 3'd1 && run[eng]);
        V13_peek_running: cover (cmd_valid && cmd == 3'd5 && run[eng]);
    end
`endif
