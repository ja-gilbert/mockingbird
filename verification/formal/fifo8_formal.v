`default_nettype none
// Proof wrapper for src/fifo8.v.  Written by Claude (docs/ai-use.md).  The
// FIFO is instantiated unchanged from src/; Yosys's `expose` command makes
// its registers (wp, rp, m0..m15) visible here as extra outputs.  Every input is a free input of the proof.
module fifo8_formal (
    input wire       clk,
    input wire       rst_n,
    input wire       flush,
    input wire       push,
    input wire [7:0] wdata,
    input wire       pop
);
    wire [7:0] rdata;
    wire       empty, full;
    wire [4:0] wp, rp;
    wire [7:0] m0, m1, m2, m3, m4, m5, m6, m7, m8, m9, m10, m11, m12, m13, m14, m15;
    fifo8 dut (
        .clk(clk), .rst_n(rst_n), .flush(flush), .push(push), .wdata(wdata), .pop(pop),
        .rdata(rdata), .empty(empty), .full(full),
        .wp(wp), .rp(rp),
        .m0(m0), .m1(m1), .m2(m2), .m3(m3), .m4(m4), .m5(m5), .m6(m6), .m7(m7),
        .m8(m8), .m9(m9), .m10(m10), .m11(m11), .m12(m12), .m13(m13), .m14(m14), .m15(m15)
    );
`include "fifo8_props.vh"
endmodule
