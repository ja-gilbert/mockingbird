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

    // ---- the frame memory (docs/isa-v1.md, "Frame memory"): what a MEM frame
    //      asks for and what RECORD and FEED do in this clock, written again
    //      from the spec.  The statements are in section F, after the engines.
    wire        f_mem    = cmd_valid && (cmd == 3'd7);            // the command edge of a MEM frame
    wire        f_put    = f_mem && (reg_addr == 3'd0) && accept_put;    // a PUT that the latch accepted
    wire        f_get    = f_mem && (reg_addr == 3'd1) && accept_get;    // a GET that the latch accepted
    wire        f_set_wp = f_mem && (reg_addr == 3'd2) && data[15];
    wire        f_set_rp = f_mem && (reg_addr == 3'd3) && data[15];
    wire        f_set    = f_set_wp || f_set_rp;                  // a pointer is written
    wire        f_rec_on = mem_record[2];                         // ROUTE: RECORD EN and SRC, FEED EN and DST
    wire [1:0]  f_src    = mem_record[1:0];
    wire        f_feed_on = mem_feed[2];
    wire [1:0]  f_dst    = mem_feed[1:0];
    wire        f_mfull  = (mem_wp + 13'd1 == mem_rp);            // 8191 follows 0: 13 bits
    wire        f_mempty = (mem_wp == mem_rp);
    reg         f_src_linked;                                     // an enabled LINK names the RX FIFO of engine SRC
    integer     fj;
    always @(*) begin
        f_src_linked = 1'b0;
        for (fj = 0; fj < NE; fj = fj + 1)
            if (link[3*fj + 2] && link[3*fj +: 2] == f_src) f_src_linked = 1'b1;
    end
    // "if the RX FIFO of engine SRC is not empty and the memory is not full, one byte moves"; "a link goes first"
    wire        f_record = f_rec_on && !rx_empty[f_src] && !f_mfull && !f_src_linked;
    // "if the head holds a byte and the TX FIFO of engine DST is not full, the head byte is taken"
    wire        f_feed   = f_feed_on && mem_head_valid && !tx_full[f_dst] && !link[3*f_dst + 2];
    wire        f_write  = f_put || f_record;                     // a byte is written in this clock
    wire        f_take   = f_get || f_feed;                       // the head byte is taken in this clock
    wire [7:0]  f_wbyte  = f_record ? rx_rdata[8*f_src +: 8] : data[7:0];
    wire        f_jump   = f_take && mem_repeat && (mem_rp == mem_end);   // "or to BEGIN when REPEAT is 1 and RP was equal to END"
    wire [12:0] f_rp_to  = f_jump ? mem_begin : f_take ? mem_rp + 13'd1 : mem_rp;   // RP after this edge, no pointer write
    // "Reading ahead": no byte is written, the head is empty, no read is under way, RP is not WP.  A pointer
    // write drops a read at its own edge, so none starts there.
    wire        f_reads  = !f_write && !mem_head_valid && !mem_read_pending && !f_mempty && !f_set;
    wire [7:0]  f_out    = mem_rp[0] ? mem_dout[15:8] : mem_dout[7:0];   // the macro's byte at RP
    reg  [7:0]  f_mhead;                                          // the head byte as loaded into the reply
    always @(posedge clk) if (h_latch && !f_cs_n) f_mhead <= mem_host_head;
    reg         f_said_full;                                      // FULL of MSTAT as loaded into the reply
    always @(posedge clk) if (h_latch && !f_cs_n) f_said_full <= mem_status[1];
    reg         f_bent;                   // since the last reset or pointer write a PUT was written to a full memory
    always @(posedge clk) f_bent <= rst_n && !f_set && (f_bent || (f_put && f_mfull));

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
        wire m_feed  = f_feed   && (f_dst == fe);                 // the frame memory feeds this TX FIFO in this clock
        wire m_rec   = f_record && (f_src == fe);                 // ... empties this RX FIFO into itself
        wire m_fed   = f_feed_on && (f_dst == fe);                // FEED names this engine
        wire m_recd  = f_rec_on  && (f_src == fe);                // RECORD names this engine
        wire [7:0] f_status = {1'b0, rx_ovf[fe], rx_full[fe], tx_empty[fe], stalled[fe], run[fe],   // the status byte
                               tx_full[fe] || en || m_fed, !rx_empty[fe] && !rx_linked[fe] && !m_recd};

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
            /*S1_tx_push*/ assert (txf_push[fe] == (h_push || link_move[fe] || m_feed));
            /*S2_tx_pop*/ assert (txf_pop[fe]  == tx_pop[fe]);
            /*S3_rx_push*/ assert (rxf_push[fe] == rx_push[fe]);
            /*S4_rx_pop*/ assert (rxf_pop[fe]  == (h_pop || link_pop[fe] || m_rec));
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
            // the same for the frame memory: of the host, a link and the memory only one uses a FIFO in a clock,
            // the host is refused on a FIFO that ROUTE names, and the byte fed is the head byte
            /*K10_one_pusher*/ assert (!(m_feed && h_push) && !(m_feed && link_move[fe]));
            /*K11_one_popper*/ assert (!(m_rec && h_pop) && !(m_rec && link_pop[fe]));
            /*K12_no_host_on_routed*/ assert (!(h_push && m_fed) && !(h_pop && m_recd));
            /*K13_feed_is_head_byte*/ assert (!m_feed || txf_wdata[8*fe +: 8] == mem_head);

            // ---- T: the status byte (docs/isa-v0.md "Status byte", docs/isa-v1.md "Host port and status
            //      byte on a linked FIFO" and "RECORD and FEED"): TX_FULL reads 1 on a TX FIFO that a link
            //      or FEED has, RX_VALID reads 0 on an RX FIFO that a link or RECORD has; the other bits
            //      show the real state
            /*T1_status*/ assert (status[8*fe +: 8] == f_status);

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
                /*I2_push_ack_holds*/ assert (!tx_full[fe] && !en && !m_fed);
            if (f_win && eng == fe && accept_pop)
                /*I3_pop_ack_holds*/ assert (!rx_empty[fe] && !rx_linked[fe] && !m_recd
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

    // ---- F: the frame memory (docs/isa-v1.md, "Frame memory").  The macro's
    //      output is free in this proof, so F1 to F4 say what the chip asks of
    //      the macro, and F9 that the head takes what the macro then puts out.
    always @(*) if (f_pv) begin
        // one port, on the chip's clock, the self-test off; it never writes and reads in one clock
        F1_one_port:     assert (fm_clk == clk && fm_men && !(fm_wen && fm_ren) && !fm_bist_en && !fm_bist_clk);
        // "A byte is written at WP": by an accepted PUT, by RECORD, and by nothing else; in a reset clock too.
        // Two bytes to a word: the even address is the low byte, and the mask keeps the other byte.
        F2_write:        assert (fm_wen == f_write);
        if (f_write) begin
            F2_address:  assert (fm_addr == mem_wp[12:1]);
            F2_byte:     assert (mem_wp[0] ? (fm_bm == 16'hFF00 && fm_din[15:8] == f_wbyte)
                                           : (fm_bm == 16'h00FF && fm_din[7:0]  == f_wbyte));
        end
        F2_one_writer:   assert (!(f_put && f_record));
        // "RECORD never writes to a full memory": in every clock.  "A write while a loop plays": an accepted
        // PUT can find the memory full (README.md, "What the proofs turned up"), and the first time since a
        // reset or a pointer write that one does, it is this case: FEED is on with REPEAT, BEGIN is WP + 1, and
        // since the latch said FULL = 0 the byte at END has left, so RP stands at BEGIN.  "In no other case is
        // a byte written to a full memory."  Until then the head holds a byte, or a read is under way, only
        // while RP is not WP.
        F3_never_full:   assert (!(f_record && f_mfull));
        if (f_put && f_mfull && !f_bent)
            F3_put_in_a_loop: assert (mem_repeat && f_feed_on && mem_rp == mem_begin);
        if (!f_bent && (mem_head_valid || mem_read_pending))
            F3_head_is_a_byte: assert (!f_mempty);
        // "Reading ahead": the macro reads the word of the byte at RP, then and only then
        F4_read:         assert (fm_ren == f_reads);
        if (f_reads)
            F4_address:  assert (fm_addr == mem_rp[12:1]);
        // "A byte is taken from the head": never from an empty head, and never while a read is under way
        F5_take_has_byte: assert (!(f_take && !mem_head_valid));
        F5_one_taker:    assert (!(f_get && f_feed));
        F5_head_or_read: assert (!(mem_head_valid && mem_read_pending));
        // MSTAT and the head byte that the host port is given: "VALID is 1 when the head holds a byte and
        // FEED is off. FULL is 1 when the memory is full or RECORD is on. The head byte of a reply reads 0
        // whenever VALID is 0"
        F6_mstat:        assert (mem_status == {6'd0, f_mfull || f_rec_on, mem_head_valid && !f_feed_on});
        F6_head_byte:    assert (mem_host_head == ((mem_head_valid && !f_feed_on) ? mem_head : 8'd0));
        // the PC frame's reply: the program counter of the engine the frame names
        F7_pc:           assert (pc_sel == pc[8*eng +: 8]);
        // "VALID = 1 in the reply of a GET frame means the head byte of the reply is exactly the byte that was taken"
        F8_get_is_reply_byte: assert (!f_get || mem_head == f_mhead);
        // "a PUT is carried out only if FULL was 0 in its reply"
        F8_put_was_offered: assert (!f_put || !f_said_full);
        // helpers: from the load of a reply to the command of its frame an accepted PUT still fits and an
        // accepted GET still has its byte, because ROUTE changes only through a MEM frame
        if (f_win && accept_put)
            I4_put_ack_holds: assert (!f_rec_on && (f_bent || !f_mfull || (mem_repeat && f_feed_on && mem_rp == mem_begin)));
        if (f_win && accept_get)
            I5_get_ack_holds: assert (mem_head_valid && !f_feed_on && mem_head == f_mhead);
        if (f_win)
            I6_put_ack_is_reply: assert (accept_put == !f_said_full);
    end
    always @(posedge clk) if (f_pv) begin
        // ---- WP: "WP + 1 follows at the same edge"; "a pointer write wins"
        if ($past(!rst_n))        F10_wp_reset: assert (mem_wp == 13'd0);
        else if ($past(f_set_wp)) F10_wp_set:   assert (mem_wp == $past(data[12:0]));
        else if ($past(f_write))  F10_wp_next:  assert (mem_wp == $past(mem_wp) + 13'd1);       // 0 follows 8191
        else                      F10_wp_hold:  assert (mem_wp == $past(mem_wp));
        // ---- RP: "RP moves on: to RP + 1, or to BEGIN when REPEAT is 1 and RP was equal to END"
        if ($past(!rst_n))        F11_rp_reset: assert (mem_rp == 13'd0);
        else if ($past(f_set_rp)) F11_rp_set:   assert (mem_rp == $past(data[12:0]));
        else if ($past(f_take))   F11_rp_next:  assert (mem_rp == $past((mem_repeat && mem_rp == mem_end)
                                                                        ? mem_begin : mem_rp + 13'd1));
        else                      F11_rp_hold:  assert (mem_rp == $past(mem_rp));
        // ---- "The writing of a byte makes WP equal to RP in one case more": the registers after an edge at
        //      which a byte was written.  WP is equal to RP there in two cases only.  Without a pointer write:
        //      REPEAT with BEGIN at WP + 1, either at the very edge at which the byte at END is taken, or as
        //      the PUT of F3_put_in_a_loop.  With an RP write at that edge: the byte is RECORD's and the host's
        //      value is WP + 1.  Two kinds of edge are left out, each for what the spec says of it.  A WP write
        //      at that edge: WP is then the host's value (F10_wp_set), so it is not the writing of the byte
        //      that moves WP.  After a PUT was written to a full memory, until the host writes WP or RP: "a
        //      write can make WP equal to RP again".  This follows from F3, F5_take_has_byte, F10 and F11; it
        //      is stated because the spec says it, and a design that breaks it breaks one of those too.
        if ($past(rst_n && f_write && !f_set_wp && (f_set_rp || !f_bent)) && mem_wp == mem_rp)
            F3_write_meets_rp: assert ($past(f_set_rp ? (f_record && data[12:0] == mem_wp + 13'd1)
                                                      : (mem_repeat && mem_begin == mem_wp + 13'd1
                                                         && (f_jump || (f_put && f_feed_on && mem_rp == mem_begin)))));
        // ---- BEGIN, END and ROUTE: written by their MEM frame and by nothing else
        if ($past(!rst_n))        F12_begin_reset: assert (mem_begin == 13'd0);
        else if ($past(f_mem && reg_addr == 3'd4)) F12_begin_set: assert (mem_begin == $past(data[12:0]));
        else                      F12_begin_hold:  assert (mem_begin == $past(mem_begin));
        if ($past(!rst_n))        F13_end_reset: assert (mem_end == 13'd0);
        else if ($past(f_mem && reg_addr == 3'd5)) F13_end_set: assert (mem_end == $past(data[12:0]));
        else                      F13_end_hold:  assert (mem_end == $past(mem_end));
        if ($past(!rst_n))        F14_route_reset: assert ({mem_repeat, mem_feed, mem_record} == 7'd0);
        else if ($past(f_mem && reg_addr == 3'd6))
                                  F14_route_set: assert ({mem_repeat, mem_feed, mem_record}
                                                         == $past({data[8], data[6:4], data[2:0]}));
        else                      F14_route_hold: assert ({mem_repeat, mem_feed, mem_record}
                                                          == $past({mem_repeat, mem_feed, mem_record}));
        // ---- the head: empty after a reset and after a pointer write, which also drops a read under way;
        //      one edge after a read the macro's byte at RP is in it; a take empties it; else it stays
        if ($past(!rst_n || f_set)) F9_head_empty: assert (!mem_head_valid && !mem_read_pending);
        else begin
            F9_read_under_way: assert (mem_read_pending == $past(f_reads));
            if ($past(mem_read_pending)) F9_head_filled: assert (mem_head_valid && mem_head == $past(f_out));
            else if ($past(f_take))      F9_head_taken:  assert (!mem_head_valid);
            else                         F9_head_stays:  assert (mem_head_valid == $past(mem_head_valid));
        end
        // the head byte changes only when the macro's byte arrives
        if ($past(rst_n && !(mem_read_pending && !f_set)))
            F9_byte_stays: assert (mem_head == $past(mem_head));
    end

    // ---- X: the line unit in the chip (docs/isa-v1.md, "Line unit").  What the
    //      unit does with its inputs is line.sby's, and what an engine does with
    //      the unit's flags is engine.sby's; these say that the chip joins the two
    //      as the section says, keeps the two registers, and gives the unit the pads.
    // the pin registers of pins 8 and 9 as the engines' OUT and SETP leave them
    // (docs/isa-v0.md: "the higher-numbered engine wins"), and as nothing else does
    reg [1:0] f_out89, f_oe89;
    integer   fp;
    always @(*) begin
        f_out89 = out_r[9:8];
        f_oe89  = oe_r[1:0];
        for (fp = 0; fp < NE; fp = fp + 1) begin
            f_out89 = (f_out89 & ~e_out_we[16*fp + 8 +: 2]) | (e_out_wdata[16*fp + 8 +: 2] & e_out_we[16*fp + 8 +: 2]);
            f_oe89  = (f_oe89  & ~e_oe_we[16*fp + 8 +: 2])  | (e_oe_wdata[16*fp + 8 +: 2]  & e_oe_we[16*fp + 8 +: 2]);
        end
    end
    always @(posedge clk) if (f_pv) begin
        // "LINEDIV and LINECFG are registers 1 and 2 of engine 0's second bank (CFG2, host
        // command 6): eng 0, reg 1 with 16 bits of data, and reg 2 with ON in data bit 0 and
        // LOW in bit 1"; "written at any time, running or stopped"; "Reset puts the two
        // registers to 0"; they "are changed by nothing but a write": not by a CLR, not by
        // a write to register 1 or 2 of another engine
        if ($past(!rst_n))
            X1_reset:   assert (linediv == 16'd0 && linecfg == 2'd0);
        else if ($past(cmd_valid && cmd == 3'd6 && eng == 2'd0 && reg_addr == 3'd1))
            X1_linediv: assert (linediv == $past(data) && linecfg == $past(linecfg));
        else if ($past(cmd_valid && cmd == 3'd6 && eng == 2'd0 && reg_addr == 3'd2))
            X1_linecfg: assert (linecfg == $past(data[1:0]) && linediv == $past(linediv));
        else
            X1_hold:    assert (linediv == $past(linediv) && linecfg == $past(linecfg));
        // "The output and direction registers of pins 8 and 9 are not changed by that.  An OUT
        // or a SETP still writes them"
        if ($past(!rst_n))
            X4_pin_registers_reset: assert (out_r[9:8] == 2'd0 && oe_r[1:0] == 2'd0);
        else
            X4_pin_registers:       assert (out_r[9:8] == $past(f_out89) && oe_r[1:0] == $past(f_oe89));
    end
    always @(*) if (f_pv) begin
        // the unit's inputs: the chip's clock and reset, the two registers as they stand
        // ("the unit at that command edge still uses the old value"), and "the two as
        // synchronized inputs, the same in[8] and in[9] that a WAIT of that clock reads"
        X2_unit_inputs:  assert (un_clk == clk && un_rst_n == rst_n && un_on == linecfg[0] && un_low_speed == linecfg[1]
                                 && un_linediv == linediv && un_dp == in_s2[8] && un_dm == in_s2[9]);
        // "the same in[8] and in[9] that a WAIT of that clock reads": every engine has at its
        // inputs 8 and 9 the levels that the unit is given as D+ and D- in that clock
        X2_same_inputs:  assert ({e_in[56], e_in[40], e_in[24], e_in[8]} == {4{un_dp}}
                                 && {e_in[57], e_in[41], e_in[25], e_in[9]} == {4{un_dm}});
        // the unit and engine 0 speak to each other and to nobody else
        X2_engine_0:     assert (e_byte[7:0] == un_ln_byte && e_waits[0] == un_ln_waits && e_ended[0] == un_ln_ended
                                 && e_held[0] == un_ln_held && un_ln_take == e_take[0] && un_ln_clear == e_clear[0]
                                 && un_ln_send == e_send[0] && un_ln_wdata == e_wdata[7:0]);
        // "Engines 1 to 3 have the four inputs at 0"
        X2_no_unit:      assert (e_byte[31:8] == 24'd0 && e_waits[3:1] == 3'd0 && e_ended[3:1] == 3'd0 && e_held[3:1] == 3'd0);
        // so what line.sby takes for granted of the unit's strobes holds in the chip (E15c of engine.sby, here again)
        X2_send_fits:    assert (!(un_ln_send && un_ln_held));
        // "While the unit sends it has both pads: uio_oe[0] and uio_oe[1] are 1 and uio_out[0]
        // and uio_out[1] are its levels for D+ and D-"; at every other time, and on every
        // other pad at all times, the pin registers show ("they show again at the edge at
        // which the unit stops sending")
        X3_pads:         assert (uio_oe[1:0]  == (un_sending ? 2'b11 : oe_r[1:0])
                                 && uio_out[1:0] == (un_sending ? {un_dm_out, un_dp_out} : out_r[9:8]));
        X3_other_pads:   assert (uio_oe[7:2] == oe_r[7:2] && uio_out[7:2] == out_r[15:10] && uo_out[6:0] == out_r[6:0]);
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
`ifndef F_CORNER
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
        // ---- the frame memory
        V14_put:         cover (f_put && data[7:0] == 8'h3C);
        V15_put_refused: cover (f_mem && reg_addr == 3'd0 && !accept_put);
        V16_get:         cover (f_get && f_mhead == 8'hA5);
        V17_get_refused: cover (f_mem && reg_addr == 3'd1 && !accept_get && h_cnt == 5'd24);
        V18_record:      cover (f_record);
        V19_feed:        cover (f_feed);
        V20_wp_wins:     cover (f_set_wp && f_write);        // a byte is written at the command edge of a WP write
        V21_rp_wins:     cover (f_set_rp && f_take);         // a byte is taken at the command edge of an RP write
        V22_repeat:      cover (f_take && mem_repeat && mem_rp == mem_end && mem_begin != mem_rp + 13'd1);
        V23_head:        cover ($past(mem_read_pending) && mem_head_valid && mem_head == 8'hC3);
        V24_read_waits:  cover (f_write && !mem_head_valid && !mem_read_pending && !f_mempty);   // a write goes first
        V25_full:        cover (f_mfull && f_rec_on && !rx_empty[f_src] && !f_src_linked);       // RECORD waits: full
        V26_pc:          cover (f_mem && reg_addr == 3'd7 && eng == 2'd2 && pc[23:16] == 8'h44);
        // the two cases of F3_write_meets_rp in which a byte is written at the edge itself: at the take of
        // the byte at END with BEGIN at WP + 1, and by RECORD at the command edge of an RP write of WP + 1
        V27_write_at_loop_take: cover (f_write && !f_set && !f_bent && f_jump && mem_begin == mem_wp + 13'd1);
        V28_record_at_rp_write: cover (f_record && f_set_rp && !mem_repeat && !f_mempty
                                       && data[12:0] == mem_wp + 13'd1);
        // ---- the line unit: both registers written; the unit sends on pads whose direction registers
        // say input; engine 0 takes a byte that the unit received, and gives it one while engine 0's
        // own OUT writes pin 9
        V30_line_registers: cover (linediv == 16'h0364 && linecfg == 2'b11);
        V31_unit_has_pads:  cover (un_sending && oe_r[1:0] == 2'b00 && uio_oe[1:0] == 2'b11 && uio_out[1:0] == 2'b01);
        V32_recv_takes:     cover (e_take[0] && un_ln_byte == 8'hA5);
        V33_out_under_unit: cover (un_sending && e_out_we[9] && e_out_wdata[9] && !out_r[9]);
    end
`endif
`endif
`ifdef F_CORNER
    // the third case of F3: a PUT is written to a full memory, the first since a reset or a pointer write.
    // It takes four frames from reset, one more than the search above goes, so it has a search of its own.
    always @(posedge clk) if (f_pv)
        V29_put_to_full: cover (f_put && f_mfull && !f_bent);
`endif
