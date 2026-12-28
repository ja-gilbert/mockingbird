// Formal properties for src/fifo8.v, F1 to F10 of README.md.  Written by
// Claude (docs/ai-use.md).  Read by Yosys only, through fifo8_formal.v.
    // ---- start of time: the first clock is a reset clock ------------------
    reg f_pv = 1'b0;                       // "past valid": 0 only in clock 0
    always @(posedge clk) f_pv <= 1'b1;
    always @(*) if (!f_pv) assume (!rst_n);

    // ---- the reference queue: the plain-English rules, written as a
    //      shift register (a different structure from the two-pointer FIFO)
    //      q_n bytes are stored; byte 0 (bits 7:0 of q) is the oldest.
    reg [127:0] q;
    reg [4:0]   q_n;
    wire q_empty = (q_n == 5'd0);
    wire q_full  = (q_n == 5'd16);
    wire q_push  = push && !q_full;        // rule: a push into a full queue is ignored
    wire q_pop   = pop  && !q_empty;       // rule: a pop from an empty queue is ignored
    wire [127:0] q_shift = {8'd0, q[127:8]};             // oldest byte leaves
    wire [4:0]   q_tail  = q_pop ? q_n - 5'd1 : q_n;     // where a new byte goes
    integer fi;
    always @(posedge clk) begin
        if (!rst_n || flush)
            q_n <= 5'd0;                   // rule: reset and flush empty the queue
        else begin
            if (q_pop) q <= q_shift;
            if (q_push)
                for (fi = 0; fi < 16; fi = fi + 1)
                    if (q_tail == fi) q[8*fi +: 8] <= wdata;
                    else if (q_pop)   q[8*fi +: 8] <= q_shift[8*fi +: 8];
            q_n <= q_n + {4'd0, q_push} - {4'd0, q_pop};
        end
    end

    // ---- F1..F3: what the outside sees is what the queue would show -------
    always @(*) if (f_pv) begin
        F1_empty: assert (empty == q_empty);
        F2_full:  assert (full  == q_full);
        F3_head:  assert (empty || rdata == q[7:0]);
    end

    // ---- the invariant that makes the proof go through by induction:
    //      it ties the FIFO's registers to the queue.
    wire [127:0] f_mem = {m15, m14, m13, m12, m11, m10, m9, m8,
                          m7, m6, m5, m4, m3, m2, m1, m0};
    wire [4:0]   f_cnt = wp - rp;          // bytes stored, modulo 32
    always @(*) if (f_pv) begin
        F4_count: assert (f_cnt == q_n);           // same number of bytes
        F5_range: assert (q_n <= 5'd16);           // never more than 16
    end
    genvar fg;
    generate for (fg = 0; fg < 16; fg = fg + 1) begin : f_slot
        wire [3:0] idx = rp[3:0] + fg;             // slot of the fg-th oldest byte
        always @(*) if (f_pv && fg < q_n)
            /*F6_same_byte*/ assert (f_mem[8*idx +: 8] == q[8*fg +: 8]);
    end endgenerate

    // ---- F7..F10: direct one-clock statements (consequences, kept because
    //      they are the sentences one would say out loud)
    always @(posedge clk) if (f_pv && $past(f_pv)) begin
        if ($past(!rst_n || flush))
            F7_flush_empties: assert (empty && !full);
        if ($past(rst_n && !flush && push && full))        // push while full
            F8_full_push_ignored: assert (wp == $past(wp) && f_mem == $past(f_mem));
        if ($past(rst_n && !flush && pop && empty))        // pop while empty
            F9_empty_pop_ignored: assert (rp == $past(rp));
        if ($past(rst_n && !flush && !pop && !empty))      // head stays until popped
            F10_head_holds: assert (!empty && rdata == $past(rdata));
    end

    // ---- reachability checks: the interesting situations do happen --------
    reg [5:0] f_pops = 6'd0;                       // successful pops since reset
    always @(posedge clk)
        if (!rst_n || flush) f_pops <= 6'd0;
        else if (pop && !empty && f_pops != 6'd63) f_pops <= f_pops + 6'd1;
    always @(posedge clk) if (f_pv) begin
        C1_full:          cover (full);
        C2_wrapped_full:  cover (full && f_pops == 6'd20);         // pointers have wrapped
        C3_push_pop_full: cover ($past(rst_n && !flush && push && pop && full) && !full);
        C4_push_pop_mid:  cover ($past(rst_n && !flush && push && pop && !full && !empty)
                                 && f_pops == 6'd18);
        C5_drain:         cover (empty && f_pops == 6'd33);        // more than two laps
    end
