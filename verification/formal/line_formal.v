`default_nettype none
// Proof wrapper for src/usb_line.v.  Written by Claude (docs/ai-use.md).  The
// unit is instantiated unchanged from src/; Yosys's `expose` command makes its
// registers visible here.  Every input is a free input of the proof: any
// LINEDIV, ON and LOW in any clock, any levels on the two lines, and the
// three strobes of engine 0 in any clock, but for one promise: no SEND
// while HELD is 1 (props/line_props.vh, "what the unit may take for granted").
module line_formal (
    input wire        clk,
    input wire        rst_n,
    input wire        on,
    input wire        low_speed,
    input wire [15:0] linediv,
    input wire        dp,
    input wire        dm,
    input wire        ln_take,
    input wire        ln_clear,
    input wire        ln_send,
    input wire [7:0]  ln_wdata
);
    wire        dp_out, dm_out, sending;
    wire [7:0]  ln_byte;
    wire        ln_waits, ln_ended, ln_held;
    // the unit's own registers, by the names of src/usb_line.v
    wire [7:0]  phase, tx_hold, tx_shift;
    wire        dp_prev, dm_prev, level_prev, seen, rx_packet;
    wire [1:0]  rx_zeros, tx_eop;
    wire [2:0]  rx_ones, rx_count, tx_ones;
    wire [6:0]  rx_shift;
    wire [3:0]  tx_left;
    usb_line dut (
        .clk(clk), .rst_n(rst_n), .on(on), .low_speed(low_speed), .linediv(linediv),
        .dp(dp), .dm(dm), .dp_out(dp_out), .dm_out(dm_out), .sending(sending),
        .ln_byte(ln_byte), .ln_waits(ln_waits), .ln_ended(ln_ended), .ln_held(ln_held),
        .ln_take(ln_take), .ln_clear(ln_clear), .ln_send(ln_send), .ln_wdata(ln_wdata),
        .phase(phase), .dp_prev(dp_prev), .dm_prev(dm_prev), .level_prev(level_prev), .seen(seen),
        .rx_packet(rx_packet), .rx_zeros(rx_zeros), .rx_ones(rx_ones), .rx_count(rx_count),
        .rx_shift(rx_shift), .tx_hold(tx_hold), .tx_shift(tx_shift), .tx_left(tx_left),
        .tx_ones(tx_ones), .tx_eop(tx_eop)
    );
`include "line_props.vh"
endmodule
