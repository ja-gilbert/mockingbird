/*
 * Copyright (c) 2026 Jamie Gilbert
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

// Top level: input synchronizer, SPI host port, per-engine config, divider,
// program memory, read-back register, engine 0's 32-word fallback memory,
// shared 8 KiB frame memory, FIFOs, engine-to-engine links, the engines
// the USB line unit beside engine 0 with LINEDIV and LINECFG,
// and the shared pin register file.
// Spec: docs/isa-v0.md, with the version 1 changes in docs/isa-v1.md.
// The engine itself is src/engine.v.
module tt_um_ja_gilbert_mockingbird #(
    parameter NENGINES = 4
) (
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    input  wire       ena,      // always 1 when the design is powered, so you can ignore it
    input  wire       clk,      // clock
    input  wire       rst_n     // reset_n - low to reset
);

    // ---- input synchronizer: in_s2 is the input space the engines see
    reg [15:0] in_s1, in_s2;
    always @(posedge clk) begin
        if (!rst_n) begin
            in_s1 <= 16'd0;
            in_s2 <= 16'd0;
        end else begin
            in_s1 <= {uio_in, ui_in};
            in_s2 <= in_s1;
        end
    end

    // ---- host port signals
    wire        cmd_valid, accept_push, accept_pop, miso;
    wire [2:0]  cmd, reg_addr;
    wire [1:0]  eng;
    wire [15:0] data;
    reg  [7:0]  status_sel, rx_head_sel;
    reg  [15:0] readback;
    reg fallback;

    wire host_eng_ok = ({30'd0, eng} < NENGINES);
    localparam EB = (NENGINES > 2) ? 2 : 1;       // index width for the arrays below
    wire [EB-1:0] eidx = eng[EB-1:0];              // only used when host_eng_ok
    reg           peek_pending;
    reg  [EB-1:0] peek_engine;

    // ---- per-engine registers (written only by the host block below)
    reg [15:0] clkdiv [0:NENGINES-1];
    reg        run    [0:NENGINES-1];
    reg        clr    [0:NENGINES-1];   // one-clock pulse
    reg [15:0] start  [0:NENGINES-1];   // LAST[15:8], START[7:0]
    reg [1:0]  shift  [0:NENGINES-1];
    reg [3:0]  jmppin [0:NENGINES-1];
    reg [15:0] poly   [0:NENGINES-1];   // lower half of CRC polynomial
    reg [15:0] polyh  [0:NENGINES-1];   // upper half of CRC polynomial
    reg [2:0]  link   [0:NENGINES-1];
    reg [7:0]  ptr    [0:NENGINES-1];   // program read/write address
    reg        rx_ovf [0:NENGINES-1];

    // ---- USB line unit configuration, engine 0 only.
    reg [15:0] linediv;                 // LINEDIV: INC [15:8], MOD [7:0]
    reg [1:0]  linecfg;                 // LINECFG: ON [0], LOW [1]

    // ---- USB line unit signals. Only engine 0 has a line unit.
    wire [7:0]            ln_byte;     // received byte
    wire                  ln_waits;    // received byte waiting
    wire                  ln_ended;    // packet end waiting
    wire                  ln_held;     // transmit holding register occupied
    wire [NENGINES-1:0]   ln_take;     // consume received byte
    wire [NENGINES-1:0]   ln_clear;    // acknowledge packet end
    wire [NENGINES-1:0]   ln_send;     // submit transmit byte
    wire [8*NENGINES-1:0] ln_wdata;    // transmit data from each engine
    wire                  usb_dp;      // D+ output level
    wire                  usb_dm;      // D- output level
    wire                  usb_sending; // line unit owns both USB pads

    wire [NENGINES-1:0]    tick, tx_empty, tx_full, rx_empty, rx_full;
    wire [NENGINES-1:0]    tx_pop, rx_push, rx_drop, stalled;
    reg  [NENGINES-1:0]    link_move, link_pop, rx_linked;   // indexed by destination, source, source
    wire [8*NENGINES-1:0]  tx_rdata, rx_rdata, rx_wdata, status;
    wire [8*NENGINES-1:0]  pc;
    wire [16*NENGINES-1:0] instr, sram_dout, out_we, out_wdata, oe_we, oe_wdata;
    
    // ---- shared frame memory
    // 8192 byte addresses with 13-bit wrapping pointers.
    // One slot is reserved to distinguish full from empty.
    reg [12:0] mem_wp, mem_rp, mem_begin, mem_end;
    reg [2:0] mem_record, mem_feed;
    reg mem_repeat;
    reg [7:0] mem_head;
    reg mem_head_valid, mem_read_pending;
    wire accept_put, accept_get;
    reg [7:0] pc_sel;
    wire [12:0] mem_wp_next = mem_wp + 13'd1;
    wire mem_empty = (mem_wp == mem_rp);
    wire mem_full = (mem_wp_next == mem_rp);
    wire mem_write;
    wire mem_read;
    wire mem_take;
    wire [7:0] mem_wdata;
    wire [11:0] mem_addr;
    wire [15:0] mem_mask, mem_dout;

    // MEM command decode. PUT and GET use acceptance flags captured
    // with the SPI reply, 16 bits before the command edge.
    wire mem_cmd = (cmd_valid && (cmd == 3'd7));
    wire mem_put = mem_cmd && (reg_addr == 3'd0) && accept_put;
    wire mem_get = mem_cmd && (reg_addr == 3'd1) && accept_get;
    wire mem_set_wp = mem_cmd && (reg_addr == 3'd2) && data[15];
    wire mem_set_rp = mem_cmd && (reg_addr == 3'd3) && data[15];
    wire mem_set_begin = mem_cmd && (reg_addr == 3'd4);
    wire mem_set_end = mem_cmd && (reg_addr == 3'd5);
    wire mem_set_route = mem_cmd && (reg_addr == 3'd6);
    wire mem_ptr_write = mem_set_wp || mem_set_rp;
    wire record_en = mem_record[2];
    wire [1:0] record_src = mem_record[1:0];
    wire feed_en = mem_feed[2];
    wire [1:0] feed_dst = mem_feed[1:0];

    // RECORD drains the selected RX FIFO and FEED fills the selected TX FIFO.
    // An enabled LINK has priority even when it cannot transfer a byte.
    wire record_move = record_en &&
                       ({30'd0, record_src} < NENGINES) &&
                       !rx_linked[record_src[EB-1:0]] &&
                       !rx_empty[record_src[EB-1:0]] &&
                       !mem_full;
    wire feed_move = feed_en &&
                     ({30'd0, feed_dst} < NENGINES) &&
                     !link[feed_dst[EB-1:0]][2] &&
                     !tx_full[feed_dst[EB-1:0]] &&
                     mem_head_valid;

    // Host-visible memory status. RECORD reserves the write side
    // and FEED reserves the read side.
    wire mem_host_full = mem_full || record_en;
    wire mem_host_valid = mem_head_valid && !feed_en;
    wire [7:0] mem_status = {6'd0, mem_host_full, mem_host_valid};
    wire [7:0] mem_host_head = mem_host_valid ? mem_head : 8'd0; 
        
    // ---- SPI host port
    host_port host (
        .clk(clk), .rst_n(rst_n),
        .cs_n(in_s2[5]), .sck(in_s2[6]), .mosi(in_s2[7]), .miso(miso),
        .eng(eng), .status(status_sel), .rx_head(rx_head_sel),
        .cmd_valid(cmd_valid), .cmd(cmd), .reg_addr(reg_addr), .data(data),
        .accept_push(accept_push), .accept_pop(accept_pop), .readback(readback),
        .mem_status(mem_status), .mem_host_head(mem_host_head), .mem_wp(mem_wp),
        .mem_rp(mem_rp),.pc(pc_sel), .accept_put(accept_put), .accept_get(accept_get)
    );
    
    // ---- frame memory transfers
    // A write due on the first reset edge still reaches SRAM at the old WP.
    assign mem_write = mem_put || record_move;
    assign mem_take = mem_get || feed_move;
    assign mem_wdata = record_move ? rx_rdata[8*record_src[EB-1:0] +: 8] : data[7:0];

    // Writes have priority on the single SRAM port.
    // Read ahead only when no byte is written, the head is empty,
    // no read is pending, RP differs from WP and neither pointer
    // is written at this edge.
    assign mem_read = !mem_write && 
                      !mem_head_valid &&
                      !mem_read_pending &&
                      !mem_empty &&
                      !mem_ptr_write;

    // Two bytes per SRAM word. Even addresses use the lower byte,
    // odd addresses the upper byte. The mask preserves the other half.
    assign mem_addr = mem_write ? mem_wp[12:1] : mem_rp[12:1];
    assign mem_mask = mem_wp[0] ? 16'hFF00 : 16'h00FF;

    // ---- frame memory registers and head pipeline
    // Reset clears the registers and preserves the SRAM contents,
    // including any write due on the first reset edge.
    always @(posedge clk) begin
        if (!rst_n) begin
            mem_wp <= 13'd0;
            mem_rp <= 13'd0;
            mem_begin <= 13'd0;
            mem_end <= 13'd0;
            mem_record <= 3'd0;
            mem_feed <= 3'd0;
            mem_repeat <= 1'b0;
            mem_head <= 8'd0;
            mem_head_valid <= 1'b0;
            mem_read_pending <= 1'b0;
        end else begin

            if (mem_set_begin) begin
                mem_begin <= data[12:0];
            end

            if (mem_set_end) begin
                mem_end <= data[12:0];
            end
            if (mem_set_route) begin 
                mem_record <= data[2:0];
                mem_feed <= data[6:4];
                mem_repeat <= data[8];
            end
            // Host pointer writes override automatic pointer updates.
            // Transfers on this edge still use the old pointers.
            if (mem_set_wp) begin
                mem_wp <= data[12:0];
            end else if (mem_write) begin
                mem_wp <= mem_wp_next;
            end

            if (mem_set_rp) begin
                mem_rp <= data[12:0];
            end else if (mem_take) begin
                if (mem_repeat && mem_rp == mem_end) begin
                    mem_rp <= mem_begin;
                end else begin
                    mem_rp <= mem_rp + 13'd1;
                end
            end

            // A write to either pointer invalidates the head and cancels any
            // pending read. Otherwise capture the SRAM byte one clock after issue.
            if (mem_ptr_write) begin
                mem_read_pending <= 1'b0;
                mem_head_valid <= 1'b0;
            end else begin
                mem_read_pending <= mem_read;

                if (mem_read_pending) begin
                    mem_head <= mem_rp[0] ? mem_dout[15:8] : mem_dout[7:0];
                    mem_head_valid <= 1'b1;
                end else if (mem_take) begin
                    mem_head_valid <= 1'b0;
                end
            end
        end
    end

    // ---- frame SRAM: 4096 x 16 bits, two bytes per word.
    // ROUTE selects up to one RX and one TX FIFO at a time.
    RM_IHPSG13_1P_4096x16_c3_bm_bist fmem (
        .A_CLK(clk),
        .A_MEN(1'b1),
        .A_WEN(mem_write),
        .A_REN(mem_read),
        .A_ADDR(mem_addr),
        .A_DIN({mem_wdata, mem_wdata}),
        .A_DOUT(mem_dout),
        .A_BM(mem_mask),
        .A_DLY(1'b1),

        .A_BIST_CLK(1'b0),
        .A_BIST_EN(1'b0),
        .A_BIST_MEN(1'b0),
        .A_BIST_WEN(1'b0),
        .A_BIST_REN(1'b0),
        .A_BIST_ADDR(12'd0),
        .A_BIST_DIN(16'd0),
        .A_BIST_BM(16'd0)
    );


    // ---- engine-to-engine LINK routing
    integer d;
    always @(*) begin
        link_move = {NENGINES{1'b0}};
        link_pop = {NENGINES{1'b0}};
        rx_linked = {NENGINES{1'b0}};

        for (d = NENGINES-1; d >= 0; d = d - 1) begin
            if (link[d][2] &&
                ({30'd0, link[d][1:0]} < NENGINES) &&
                !rx_linked[link[d][EB-1:0]]) begin

                rx_linked[link[d][EB-1:0]] = 1'b1;

                if (!rx_empty[link[d][EB-1:0]] &&
                    !tx_full[d]) begin

                    link_move[d] = 1'b1;
                    link_pop[link[d][EB-1:0]] = 1'b1;

                end
            end
        end
    end

    genvar e;
    generate
        for (e = 0; e < NENGINES; e = e + 1) begin : g
            wire sel = cmd_valid && host_eng_ok && ({30'd0, eng} == e);
            wire [EB-1:0] link_src = link[e][EB-1:0];

            // LAST = 0 defaults to the original 64-word program space.
            wire [7:0] program_last = (start[e][15:8] == 8'd0) ? 8'd63 : start[e][15:8];

            // divider: a tick every CLKDIV clocks while running; 0 and 1 mean every clock
            reg  [15:0] divcnt;
            wire [15:0] last = (clkdiv[e] <= 16'd1) ? 16'd0 : clkdiv[e] - 16'd1;
            assign tick[e] = run[e] && (divcnt == last);
            always @(posedge clk) begin
                if (!rst_n || clr[e] || !run[e])      // held at zero while stopped
                    divcnt <= 16'd0;
                else
                    divcnt <= tick[e] ? 16'd0 : divcnt + 16'd1;
            end

            // Program memory; PROG writes and PEEK reads at ptr while stopped;
            // in every other clock the macro reads at the engine's fetch.
            wire [7:0] fetch_addr;
            wire load = sel && cmd == 3'd1 && !run[e];
            wire peek = sel && cmd == 3'd5 && !run[e];
            wire [7:0] sram_addr = (load || peek) ? ptr[e] : fetch_addr;

            RM_IHPSG13_1P_256x16_c2_bm_bist sram (
                .A_CLK(clk),
                .A_MEN(1'b1),
                .A_WEN(load),
                .A_REN(!load),
                .A_ADDR(sram_addr),
                .A_DIN(data),
                .A_DOUT(sram_dout[16*e +: 16]),
                .A_BM(16'hFFFF),
                .A_DLY(1'b1),

                .A_BIST_CLK(1'b0),
                .A_BIST_EN(1'b0),
                .A_BIST_MEN(1'b0),
                .A_BIST_WEN(1'b0),
                .A_BIST_REN(1'b0),
                .A_BIST_ADDR(8'd0),
                .A_BIST_DIN(16'd0),
                .A_BIST_BM(16'd0)
            );
            
            // ROUTE reserves a FIFO for as long as its enable is set.
            // A push or pop occurs only when the transfer can proceed.
            wire record_sel = record_en && ({30'd0, record_src} == e);
            wire feed_sel = feed_en && ({30'd0, feed_dst} == e);
            wire record_pop = record_sel && record_move;
            wire feed_push = feed_sel && feed_move;

            fifo8 txf (
                .clk(clk), .rst_n(rst_n), .flush(clr[e]),
                .push((sel && cmd == 3'd3 && accept_push) || link_move[e] || feed_push),
                .wdata(link_move[e] ? rx_rdata[8*link_src +: 8] : feed_push ? mem_head : data[7:0]),
                .pop(tx_pop[e]), .rdata(tx_rdata[8*e +: 8]),
                .empty(tx_empty[e]), .full(tx_full[e])
            );
            fifo8 rxf (
                .clk(clk), .rst_n(rst_n), .flush(clr[e]),
                .push(rx_push[e]), .wdata(rx_wdata[8*e +: 8]),
                .pop((sel && cmd == 3'd4 && accept_pop) || link_pop[e] || record_pop),
                .rdata(rx_rdata[8*e +: 8]),
                .empty(rx_empty[e]), .full(rx_full[e])
            );
            engine core (
                .clk(clk), .rst_n(rst_n), .tick(tick[e]), .clr(clr[e]),
                .start_pc(start[e][7:0]), .last(program_last), .out_right(shift[e][0]), .in_right(shift[e][1]),
                .jmppin(jmppin[e]), .pc(pc[8*e +: 8]), .instr(instr[16*e +: 16]),
                .in_pins(in_s2),
                .out_we(out_we[16*e +: 16]), .out_wdata(out_wdata[16*e +: 16]),
                .oe_we(oe_we[16*e +: 16]), .oe_wdata(oe_wdata[16*e +: 16]),
                .tx_empty(tx_empty[e]), .tx_rdata(tx_rdata[8*e +: 8]), .tx_pop(tx_pop[e]),
                .rx_full(rx_full[e]), .rx_push(rx_push[e]), .rx_wdata(rx_wdata[8*e +: 8]),
                .rx_drop(rx_drop[e]),
                .ln_byte(e == 0 ? ln_byte : 8'd0), .ln_waits(e == 0 ? ln_waits : 1'b0),
                .ln_ended(e == 0 ? ln_ended : 1'b0), .ln_held(e == 0 ? ln_held : 1'b0),
                .ln_take(ln_take[e]), .ln_clear(ln_clear[e]),
                .ln_send(ln_send[e]), .ln_wdata(ln_wdata[8*e +: 8]),
                .poly({polyh[e], poly[e]}), .stalled(stalled[e]), .fetch(fetch_addr)
            );

            // Hide RX data from the host while LINK or RECORD owns the RX FIFO.
            // Report TX_FULL while LINK or FEED owns the TX FIFO.
            assign status[8*e +: 8] = {1'b0, rx_ovf[e], rx_full[e], tx_empty[e],
                                       stalled[e], run[e],
                                       (tx_full[e] || link[e][2] || feed_sel),
                                       (!rx_empty[e] && !rx_linked[e] && !record_sel)};
            
            if (e == 0) begin : fallback_mem

                // Fallback memory declaration
                reg [15:0] ff_mem [0:31];

                // Fallback memory write logic
                always @(posedge clk) begin
                    if (load && (ptr[e] < 8'd32)) begin
                        ff_mem[ptr[e][4:0]] <= data;
                    end
                end
                // Fallback selection
                assign instr[16*e +: 16] = 
                    fallback ? ff_mem[pc[4:0]] : sram_dout[16*e +: 16];

            end else begin : normal_mem
                assign instr[16*e +: 16] = sram_dout[16*e +: 16];
            end
        end
    endgenerate

    // ---- USB line unit shared with engine 0 on pins 8 and 9.
    usb_line line_unit (
        .clk       (clk),
        .rst_n     (rst_n),
        .on        (linecfg[0]),
        .low_speed (linecfg[1]),
        .linediv   (linediv),
        // Read the same synchronized inputs as WAIT.
        .dp        (in_s2[8]),
        .dm        (in_s2[9]),
        .dp_out    (usb_dp),
        .dm_out    (usb_dm),
        .sending   (usb_sending),
        .ln_byte   (ln_byte),
        .ln_waits  (ln_waits),
        .ln_ended  (ln_ended),
        .ln_held   (ln_held),
        .ln_take   (ln_take[0]),
        .ln_clear  (ln_clear[0]),
        .ln_send   (ln_send[0]),
        .ln_wdata  (ln_wdata[7:0])
    );

    // ---- host command execution and config registers
    integer i;
    always @(posedge clk) begin
        if (!rst_n) begin
            readback     <= 16'd0;
            peek_pending <= 1'b0;
            peek_engine  <= {EB{1'b0}};
            fallback     <= 1'b0;
            linediv      <= 16'd0;
            linecfg      <= 2'd0; // The line unit is disabled after a chip is reset.
            for (i = 0; i < NENGINES; i = i + 1) begin
                clkdiv[i] <= 16'd0;
                run[i]    <= 1'b0;
                clr[i]    <= 1'b0;
                start[i]  <= 16'd0;
                shift[i]  <= 2'd0;
                jmppin[i] <= 4'd0;
                poly[i]   <= 16'd0;
                polyh[i]  <= 16'd0;
                link[i]   <= 3'd0;
                ptr[i]    <= 8'd0;
                rx_ovf[i] <= 1'b0;
            end
        end else begin
            peek_pending <= 1'b0;

            if (peek_pending)
                readback <= sram_dout[16*peek_engine +: 16];
                
            for (i = 0; i < NENGINES; i = i + 1) begin
                clr[i] <= 1'b0;
                if (rx_drop[i]) rx_ovf[i] <= 1'b1;
                if (clr[i])     rx_ovf[i] <= 1'b0;
            end
            if (cmd_valid && host_eng_ok) begin
                case (cmd)
                    3'd1: if (!run[eidx])                        // PROG: word written in g[eidx]
                              ptr[eidx] <= ptr[eidx] + 8'd1;
                    3'd2: case (reg_addr)                        // CFG
                        3'd0: clkdiv[eidx] <= data;
                        3'd1: begin
                            run[eidx] <= data[0];
                            clr[eidx] <= data[1];
                            if (data[2] && !rx_drop[eidx])
                                rx_ovf[eidx] <= 1'b0;
                        end
                        3'd2: start[eidx]  <= data;
                        3'd3: shift[eidx]  <= data[1:0];
                        3'd4: jmppin[eidx] <= data[3:0];
                        3'd5: ptr[eidx]    <= data[7:0];
                        3'd6: link[eidx]   <= data[2:0];
                        3'd7: begin
                            poly[eidx]   <= data;
                            polyh[eidx]  <= 16'd0;
                        end
                        default: ;
                    endcase
                    3'd5: if (!run[eidx]) begin
                        ptr[eidx]    <= ptr[eidx] + 8'd1;
                        peek_pending <= 1'b1;
                        peek_engine  <= eidx;
                    end
                    3'd6: if (reg_addr == 3'd0) begin // CFG2
                              polyh[eidx] <= data;
                          end else if (reg_addr == 3'd1 && eng == 2'd0) begin
                                // LINEDIV: line bit clock increment and modulus.
                                linediv <= data;
                          end else if (reg_addr == 3'd2 && eng == 2'd0) begin
                                // LINECFG: enable and low-speed selection.
                                linecfg <= data[1:0];
                          end else if (reg_addr == 3'd7 && eng == 2'd0 && !run[0])
                              fallback <= data[0];
                    default: ;                                   // STATUS, PUSH and POP use the FIFOs above. MEM is handled separately.
                endcase
            end
        end
    end

    // Status, RX head and program counter of the addressed engine at the host latch.
    always @(*) begin
        status_sel  = 8'd0;
        rx_head_sel = 8'd0;
        pc_sel = 8'd0;
        if (host_eng_ok) begin
            status_sel  = status[8*eidx +: 8];
            if (status_sel[0])                   // RX head reads zero when empty, linked or reserved by RECORD.
                rx_head_sel = rx_rdata[8*eidx +: 8];
            pc_sel = pc[8*eidx +: 8];
        end
    end

    // ---- shared pin register file: later (higher) engines win a same-cycle write
    reg [15:0] out_r;
    reg [7:0]  oe_r;
    integer k, b;
    always @(posedge clk) begin
        if (!rst_n) begin
            out_r <= 16'd0;
            oe_r  <= 8'd0;
        end else begin
            for (k = 0; k < NENGINES; k = k + 1) begin
                for (b = 0; b < 16; b = b + 1)
                    if (out_we[16*k + b]) out_r[b] <= out_wdata[16*k + b];
                for (b = 8; b < 16; b = b + 1)
                    if (oe_we[16*k + b]) oe_r[b-8] <= oe_wdata[16*k + b];
            end
        end
    end

    assign uo_out  = {miso, out_r[6:0]};   // output 7 is the host port's MISO
    // USB owns pins 8 and 9 only while sending.
    // Engine writes continue updating the underlying pin registers.
    assign uio_out = {out_r[15:10], usb_sending ? {usb_dm, usb_dp} : out_r[9:8]};
    assign uio_oe  = {oe_r[7:2],    usb_sending ? 2'b11            : oe_r[1:0]};

    // Engines 1 to 3 have no line unit.
    // The unit reads only engine 0's bits of these signals.
    wire _unused = &{ena, out_r[7], ln_take, ln_clear, ln_send, ln_wdata, 1'b0};

endmodule
