`default_nettype none
// Proof harness for the SPI host port from the chip's pins: src/host_port.v
// behind a two-flop synchronizer, with a host that is free to do anything
// the timing rules allow.  Written by Claude (docs/ai-use.md).  README.md,
// "The host port: every frame, at any phase", says what is proven.
//
// Time.  The pins move at any moment, not on the core clock.  n_cs, n_sck and
// n_mosi are the pin levels just before a clock edge, so a change that shows
// at an edge happened at some moment since the edge before.  If it happened
// very close to the edge, the first flop can still take the old level; it
// then takes the new one at the next edge.  late_cs, late_sck and late_mosi
// say so, freely and for each pin on its own.
//
// The numbers of the rules, in core clocks, can be changed with -D. The tasks
// of host.sby from `low` on do so, to show which rules are needed.
`ifndef HIGH
`define HIGH 4      // SCK high at least
`endif
`ifndef LOW
`define LOW 4       // SCK low at least
`endif
`ifndef LEAD
`define LEAD 4      // CS low before the first SCK rise
`endif
`ifndef TAIL
`define TAIL 4      // CS low after the 24th SCK rise
`endif
`ifndef GAP
`define GAP 4       // CS high between frames
`endif
`ifndef IDLE
`define IDLE 2      // SCK low before CS falls
`endif
module host_pins (
    input wire       clk,
    input wire       rst_n,                         // free: a reset in any clock
    input wire       n_cs, n_sck, n_mosi,           // free, within the rules below
    input wire       late_cs, late_sck, late_mosi,  // free
    input wire [7:0] status, rx_head,               // of the addressed engine: free in every clock
    input wire [15:0] readback,                     // the chip's read-back register: free in every clock
    input wire [7:0] mem_status, mem_host_head,     // the frame memory's MSTAT and head byte: free in every clock
    input wire [12:0] mem_wp, mem_rp,               // its two pointers: free in every clock
    input wire [7:0] pc                             // the program counter of the addressed engine: free in every clock
);
    localparam [7:0] ID = 8'h6D;                    // docs/isa-v1.md, "The ID byte"
    reg f_pv = 1'b0;
    always @(posedge clk) f_pv <= 1'b1;
    always @(*) if (!f_pv) assume (!rst_n);         // the first clock is a reset clock

    // ---- the pins at the edge before, and the clocks since each one's last change (8 = 8 or more)
    reg       p_cs, p_sck, p_mosi;
    reg [3:0] t_cs, t_sck;
    wire c_cs = n_cs != p_cs, c_sck = n_sck != p_sck, c_mosi = n_mosi != p_mosi;
    wire frame = !n_cs && !p_cs;
    wire rise  = frame && c_sck && n_sck;           // an SCK rise inside a frame
    wire fall  = frame && c_sck && !n_sck;
    reg  missed;                                    // the first flop missed the SCK rise of the edge before
    reg [3:0] t_rst;                                // clocks since the last reset clock (9 = 9 or more)
    always @(posedge clk) begin
        p_cs <= n_cs; p_sck <= n_sck; p_mosi <= n_mosi;
        t_cs   <= !rst_n ? 4'd8 : c_cs  ? 4'd1 : t_cs  >= 4'd8 ? 4'd8 : t_cs  + 4'd1;
        t_sck  <= !rst_n ? 4'd8 : c_sck ? 4'd1 : t_sck >= 4'd8 ? 4'd8 : t_sck + 4'd1;
        missed <= rst_n && rise && late_sck;
        t_rst  <= !rst_n ? 4'd0 : t_rst >= 4'd9 ? 4'd9 : t_rst + 4'd1;
    end

    // ---- what the host did in this frame; kept after CS rises, until the next frame starts
    reg [4:0]  k;                                   // SCK rises (25 = 25 or more)
    reg [4:0]  f;                                   // SCK falls (24 = 24 or more)
    reg [23:0] sent;                                // MOSI at the first 24 rises
    wire [4:0] k_now = rise && k != 5'd25 ? k + 5'd1 : k;
    always @(posedge clk)
        if (!rst_n || (c_cs && !n_cs)) begin k <= 5'd0; f <= 5'd0; end
        else begin
            k <= k_now;
            if (fall && f != 5'd24) f <= f + 5'd1;
            if (rise && k < 5'd24) sent <= {sent[22:0], n_mosi};
        end

    // ---- the rules: docs/isa-v0.md "Electrical rules", docs/isa-v1.md "Host port timing" and "Rules for the host's pins"
    //      A reset can come at any moment of a frame, and while rst_n is low the pins may do anything (the spec asks for
    //      CS high and SCK low then too). For the 8 clocks after it the host rests.
    always @(*) if (rst_n && t_rst < 4'd8) assume (n_cs && !n_sck);
    else if (rst_n) begin
        assume (!(fall && t_sck < `HIGH));
        assume (!(rise && t_sck < `LOW));
        assume (!(rise && t_cs < `LEAD));
        assume (!(c_cs && n_cs && k == 5'd24 && p_sck && t_sck < `TAIL));
        assume (!(c_cs && !n_cs && t_cs < `GAP));
        assume (!(c_cs && !n_cs && (n_sck || c_sck || t_sck < `IDLE)));           // mode 0, and rule 1 of isa-v1
`ifndef RACE
        assume (!(c_cs && n_cs && c_sck && n_sck && k == 5'd23));                 // rule 2 of isa-v1
`endif
        assume (!(rise && c_mosi));                                               // MOSI stable before the rise
`ifndef HOLD
        assume (!(missed && c_mosi));                                             // ... and until a flop has taken it
`endif
    end

    // ---- the synchronizer of src/project.v
    reg s1_cs, s1_sck, s1_mosi, s2_cs, s2_sck, s2_mosi;
    wire i_cs   = c_cs   && late_cs   ? p_cs   : n_cs;
    wire i_sck  = c_sck  && late_sck  ? p_sck  : n_sck;
    wire i_mosi = c_mosi && late_mosi ? p_mosi : n_mosi;
    always @(posedge clk)
        if (!rst_n) {s1_cs, s1_sck, s1_mosi, s2_cs, s2_sck, s2_mosi} <= 6'd0;
        else        {s1_cs, s1_sck, s1_mosi, s2_cs, s2_sck, s2_mosi} <= {i_cs, i_sck, i_mosi, s1_cs, s1_sck, s1_mosi};

    wire        miso, cmd_valid, accept_push, accept_pop, accept_put, accept_get;
    wire [1:0]  eng;
    wire [2:0]  cmd, reg_addr;
    wire [15:0] data;
    wire        sck_d, latch;                       // made visible by `expose`, for the helpers only
    wire [23:0] sh_in, sh_out;
    wire [4:0]  cnt;
    host_port dut (
        .clk(clk), .rst_n(rst_n), .cs_n(s2_cs), .sck(s2_sck), .mosi(s2_mosi), .miso(miso), .eng(eng),
        .status(status), .rx_head(rx_head), .readback(readback), .cmd_valid(cmd_valid), .cmd(cmd), .reg_addr(reg_addr), .data(data),
        .accept_push(accept_push), .accept_pop(accept_pop),
        .mem_status(mem_status), .mem_host_head(mem_host_head), .mem_wp(mem_wp), .mem_rp(mem_rp), .pc(pc),
        .accept_put(accept_put), .accept_get(accept_get),
        .sck_d(sck_d), .latch(latch), .sh_in(sh_in), .sh_out(sh_out), .cnt(cnt)
    );

    // ---- edge 0 of an SCK rise is the clock edge at which the first flop takes it (docs/isa-v1.md). x_1 is 1
    //      after edge 0, x_2 after edge 1 and x_3 after edge 2, so in the clock that ends with edge 3
    wire edge0 = !s1_sck && i_sck && !n_cs;
    reg r8_1, r8_2, r8_3, r24_1, r24_2, r24_3;
    always @(posedge clk)
        if (!rst_n) {r8_1, r8_2, r8_3, r24_1, r24_2, r24_3} <= 6'd0;
        else begin
            {r8_1, r8_2, r8_3}    <= {edge0 && k_now == 5'd8,  r8_1,  r8_2};
            {r24_1, r24_2, r24_3} <= {edge0 && k_now == 5'd24, r24_1, r24_2};
        end

    // ---- the reply the host has to read: the ID, then status and rx_head as they stand before edge 3 of the 8th rise.
    //      In a frame whose command is 5 (PEEK, docs/isa-v1.md "Reading the program memory back") the read-back
    //      register as it stands then is sent in their place, whatever the engine. In a frame whose command is 7
    //      (MEM, docs/isa-v1.md "The MEM frame") the reg field chooses: 2 the write pointer, 3 the read pointer, each
    //      under three zeros, 7 the status and the program counter of the addressed engine, any other the frame
    //      memory's MSTAT and head byte. `kind` is the frame's command: MOSI at its first three rises. `field` is
    //      its reg field: MOSI at rises 6 to 8.
    reg [2:0]  kind, field;
    reg [15:0] took, took_st;                       // the 16 bits sent; status and rx_head at that moment
    reg [7:0]  took_ms;                             // MSTAT at that moment
    reg        taken;
    wire [15:0] f_mem = field == 3'd2 ? {3'd0, mem_wp} : field == 3'd3 ? {3'd0, mem_rp}
                      : field == 3'd7 ? {status, pc} : {mem_status, mem_host_head};
    always @(posedge clk) begin
        if (rst_n && rise && k < 5'd3) kind <= {kind[1:0], n_mosi};
        if (rst_n && rise && k >= 5'd5 && k < 5'd8) field <= {field[1:0], n_mosi};
        if (r8_3) begin
            took    <= (kind == 3'd5) ? readback : (kind == 3'd7) ? f_mem : {status, rx_head};
            took_st <= {status, rx_head};
            took_ms <= mem_status;
        end
        taken <= rst_n && !(c_cs && !n_cs) && (taken || r8_3);
    end
    wire [23:0] want = {ID, took};
    wire [4:0]  c = k > 5'd24 ? 5'd24 : k;

    always @(*) if (f_pv) begin
        // ---- what is claimed
        P1_when:  assert (cmd_valid == r24_3);                                  // once a frame, at edge 3 of rise 24
        if (cmd_valid) P2_bits:  assert ({cmd, eng, reg_addr, data} == sent);
        if (rst_n && rise && k < 5'd24) P3_miso:  assert (miso == want[23 - k]);     // read by the host at its own SCK rise
        if (rst_n && rise && k >= 5'd8) P3_taken: assert (taken);
        if (cmd_valid) P4_accept: assert (accept_push == !took_st[9] && accept_pop == took_st[8]);
        // the two flags of the frame memory: a PUT is accepted if FULL was 0 in the reply, a GET if VALID was 1
        if (cmd_valid) P4_memory: assert (accept_put == !took_ms[1] && accept_get == took_ms[0]);
        if (latch && !p_cs) P5_engine: assert (eng == sent[4:3] && r8_3);       // the status asked for is that engine's
        if (rst_n && rise && k >= 5'd24) P6_zeros: assert (!miso);              // after 24 bits
        if (p_cs && t_cs >= 4'd4 && t_rst >= 4'd3) P7_idle: assert (!miso);     // docs/isa-v1.md, "MISO is always driven"

`ifndef SEARCH
        // ---- helpers that make the induction close: they tie the port's registers to the host's own count
        N1_range: assert (t_cs >= 4'd1 && t_cs <= 4'd8 && t_sck >= 4'd1 && t_sck <= 4'd8 && t_rst <= 4'd9
                          && k <= 5'd25 && f <= 5'd24 && cnt <= 5'd24);
        if (t_rst <= 4'd8) N2_reset: assert (k == 5'd0 && !taken && t_cs >= t_rst && t_sck >= t_rst);
        if (t_rst >= 4'd1 && t_rst <= 4'd8) N2_rest: assert (p_cs && !p_sck);
        if (!p_cs && t_rst != 4'd0) N3_falls: assert (k == 5'd25 ? f == 5'd24 : {4'd0, p_sck} + f == k);
        if (t_rst != 4'd0 && k == 5'd1) N8_kind1: assert (kind[0] == sent[0]);
        if (t_rst != 4'd0 && k == 5'd2) N8_kind2: assert (kind[1:0] == sent[1:0]);
        if (t_rst != 4'd0 && k >= 5'd3) N8_kind:  assert ({21'd0, kind} == ((sent >> (c - 5'd3)) & 24'd7));
        if (t_rst != 4'd0 && k == 5'd6) N9_field1: assert (field[0] == sent[0]);
        if (t_rst != 4'd0 && k == 5'd7) N9_field2: assert (field[1:0] == sent[1:0]);
        if (t_rst != 4'd0 && k >= 5'd8) N9_field:  assert ({21'd0, field} == ((sent >> (c - 5'd8)) & 24'd7));
        if (t_rst >= 4'd3) begin
            if (t_cs  >= 4'd2) N4_s1:  assert (s1_cs == p_cs);
            if (t_cs  >= 4'd3) N4_s2:  assert (s2_cs == p_cs);
            if (t_sck >= 4'd2) N5_s1:  assert (s1_sck == p_sck);
            if (t_sck >= 4'd3) N5_s2:  assert (s2_sck == p_sck);
            if (t_sck >= 4'd4) N5_d:   assert (sck_d == p_sck);
            if (p_cs && t_cs >= 4'd4) N6_high: assert (cnt == 5'd0 && !latch && !cmd_valid && sh_out == {ID, 16'd0}
                                                       && !r8_1 && !r8_2 && !r8_3 && !r24_1 && !r24_2 && !r24_3);
            if (!p_cs && t_cs >= 4'd4 && t_sck >= 4'd4) begin          // in a frame, and the last SCK edge has arrived
                N7_count: assert (cnt == c && !r8_1 && !r8_2 && !r24_1 && !r24_2);
                N7_bits:  assert (((sh_in ^ sent) & ~(24'hFFFFFF << c)) == 24'd0);
                N7_latch: assert (latch == r8_3 && (!latch || c == 5'd8) && taken == (c >= 5'd8 && !latch));
                N7_out:   assert (sh_out == ({ID, taken ? took : 16'd0} << f));
                if (c >= 5'd8) N7_eng: assert (eng == ((sent >> (c - 5'd5)) & 24'd3));
                if (taken) N7_accept: assert (accept_push == !took_st[9] && accept_pop == took_st[8]);
                if (taken) N7_memory: assert (accept_put == !took_ms[1] && accept_get == took_ms[0]);
            end
        end
`endif
    end

`ifdef SEARCH
    // ---- for the searches only (every task of host.sby but prove), never for the proof: a host that moves SCK as
    //      soon as the rules allow, so that a whole frame fits into a short search
    always @(*) if (rst_n && t_rst >= 4'd8) begin
        if (frame) assume (c_sck == (p_sck ? t_sck >= `HIGH : t_sck >= `LOW && t_cs >= `LEAD));
        if (p_cs && t_cs == 4'd8) assume (!n_cs);
    end
    always @(*) if (f_pv) assume (rst_n);
`ifdef ONE_FRAME
    // ... and to reach the 24th bit in minutes: one fixed word on MOSI, changed after SCK falls, CS low up to bit 23
    // at least, and edges taken late only at the first bit and from bit 23 on
`ifdef PEEK
    localparam [23:0] WORD = 24'hA4A55A;            // the same frame with command 5
`elsif MEM
    localparam [23:0] WORD = {3'd7, 2'd0, 3'd`MEM, 16'hA55A};      // ... with command 7 and this reg field
`else
    localparam [23:0] WORD = 24'h64A55A;
`endif
    always @(*) if (rst_n && t_rst >= 4'd8) begin
        assume (n_mosi == (f < 5'd24 ? WORD[23 - f] : 1'b0) && !late_mosi);
        if (c_cs && n_cs) assume (k >= 5'd23);
        if (k != 5'd0 && k < 5'd23) assume (!late_sck && !late_cs);
    end
`endif
`endif

    // ---- situations that must be possible, or the claims above say nothing
    reg [1:0] frames;                               // commands since the last reset
    always @(posedge clk) frames <= !rst_n ? 2'd0 : cmd_valid && frames != 2'd3 ? frames + 2'd1 : frames;
    reg [1:0] seen;                                 // an SCK rise was taken late, one was taken on time
    always @(posedge clk) seen <= !rst_n ? 2'd0 : seen | {rise && late_sck, rise && !late_sck};
    always @(posedge clk) if (f_pv) begin
`ifdef PEEK
        // a whole PEEK frame: the host read the read-back register, and status and rx_head were something else
        V5_peek:    cover (cmd_valid && sent == 24'hA4A55A && took == 16'hBEEF && took_st == 16'h1234 && seen == 2'd3);
`elsif MEM
        // a whole MEM frame of each kind: the host read what its reg field asks for, and status and rx_head were
        // something else. In the PUT frame the latch said FULL = 0 and VALID = 1, in the others the opposite.
        if (`MEM == 0) V6_put: cover (cmd_valid && sent == WORD && took == 16'h01C3 && took_st == 16'h1234 && seen == 2'd3
                                      && accept_put && accept_get);
        if (`MEM == 2) V7_wp:  cover (cmd_valid && sent == WORD && took == 16'h1EEF && took_st == 16'h1234 && seen == 2'd3
                                      && !accept_put && !accept_get);
        if (`MEM == 3) V8_rp:  cover (cmd_valid && sent == WORD && took == 16'h0ACE && took_st == 16'h1234 && seen == 2'd3
                                      && !accept_put && !accept_get);
        if (`MEM == 7) V9_pc:  cover (cmd_valid && sent == WORD && took == 16'h12C7 && took_st == 16'h1234 && seen == 2'd3
                                      && !accept_put && !accept_get);
`else
        V1_command: cover (cmd_valid && sent == 24'h64A55A && took == 16'h1234 && seen == 2'd3);
        V2_second:  cover (rise && k == 5'd0 && frames == 2'd1);
        V3_long:    cover (rise && k == 5'd25);
        V4_cut:     cover (c_cs && n_cs && k == 5'd23);
`endif
    end
endmodule
