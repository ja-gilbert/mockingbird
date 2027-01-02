`default_nettype none
// Proof wrapper for src/engine.v.  Written by Claude (docs/ai-use.md).  The
// engine is instantiated unchanged from src/; Yosys's `expose` command makes
// x, y, isr, osr, crc, delay and crc_bit visible here.  Every input is a free
// input of the proof: any instruction word, any pin levels, any FIFO flags, any
// poly, any last word, any byte and any flags of the line unit, tick and clr in
// any clock.
module engine_formal (
    input wire        clk,
    input wire        rst_n,
    input wire        tick,
    input wire        clr,
    input wire [7:0]  start_pc,
    input wire [7:0]  last,
    input wire        out_right,
    input wire        in_right,
    input wire [3:0]  jmppin,
    input wire [31:0] poly,
    input wire [15:0] instr,
    input wire [15:0] in_pins,
    input wire        tx_empty,
    input wire [7:0]  tx_rdata,
    input wire        rx_full,
    input wire [7:0]  ln_byte,
    input wire        ln_waits,
    input wire        ln_ended,
    input wire        ln_held
);
    wire [7:0]  pc, fetch;
    wire [15:0] out_we, out_wdata, oe_we, oe_wdata;
    wire        tx_pop, rx_push, rx_drop, stalled;
    wire [7:0]  rx_wdata;
    wire [7:0]  x, y, isr, osr;
    wire [31:0] crc;
    wire [3:0]  delay;
    wire [2:0]  crc_bit;
    wire        ln_take, ln_clear, ln_send;
    wire [7:0]  ln_wdata;
    engine dut (
        .clk(clk), .rst_n(rst_n), .tick(tick), .clr(clr), .start_pc(start_pc), .last(last),
        .out_right(out_right), .in_right(in_right), .jmppin(jmppin), .poly(poly), .pc(pc), .fetch(fetch),
        .instr(instr), .in_pins(in_pins),
        .out_we(out_we), .out_wdata(out_wdata), .oe_we(oe_we), .oe_wdata(oe_wdata),
        .tx_empty(tx_empty), .tx_rdata(tx_rdata), .tx_pop(tx_pop),
        .rx_full(rx_full), .rx_push(rx_push), .rx_wdata(rx_wdata), .rx_drop(rx_drop),
        .ln_byte(ln_byte), .ln_waits(ln_waits), .ln_ended(ln_ended), .ln_held(ln_held),
        .ln_take(ln_take), .ln_clear(ln_clear), .ln_send(ln_send), .ln_wdata(ln_wdata),
        .stalled(stalled),
        .x(x), .y(y), .isr(isr), .osr(osr), .crc(crc), .delay(delay), .crc_bit(crc_bit)
    );
`include "engine_props.vh"
endmodule
